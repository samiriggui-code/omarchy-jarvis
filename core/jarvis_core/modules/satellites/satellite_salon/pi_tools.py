"""Accès au Pi du salon (déploiement du satellite) : clé SSH dédiée posée avec le mot de passe du Pi, puis commandes.

Avant, Jarvis n'avait AUCUN moyen de recevoir le mot de passe du Pi (la fenêtre de mot de passe ne servait qu'au sudo de
ce PC) : il demandait l'utilisateur, ouvrait une fenêtre inutile, et tournait en rond.

  pi cle      : clé ~/.ssh/jarvis_pi_ed25519 (créée si besoin), mot de passe du Pi tapé UNE fois dans la fenêtre de
                l'interface, clé déposée (ssh-copy-id), connexion vérifiée, core/.env complété (JARVIS_PI_SSH_*).
  pi commande : une commande sur le Pi, par la clé. Lecture évidente (command_impact) : libre ; tout le reste est une
                action critique (socle/securite/critique.py : visage du propriétaire reconnu, puis son accord vocal).
  pi sudo     : une commande en sudo sur le Pi (installation du satellite) : mot de passe du Pi tapé dans la fenêtre,
                passé au sudo distant par l'entrée standard.
  pi copier   : copie d'un projet de ~/Projects vers le Pi (rsync par la clé), sans .git, .venv, node_modules.
Le mot de passe ne passe que par la mémoire du processus enfant : jamais journalisé, jamais écrit, jamais au cerveau.
"""
from __future__ import annotations

import asyncio
import os
import re
import shlex
import tempfile
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

CLE = Path.home() / ".ssh" / "jarvis_pi_ed25519"
ENV = Path(__file__).resolve().parents[4] / ".env"
_HOTE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")
_USER = re.compile(r"^[a-z_][a-z0-9_\-]{0,31}$")


def _cfg() -> tuple[str, str]:
    return os.environ.get("JARVIS_PI_SSH_HOST", "").strip(), os.environ.get("JARVIS_PI_SSH_USER", "").strip()


def _ecrire_env(valeurs: dict[str, str]) -> None:
    """Range l'accès au Pi dans jarvis.toml quand il existe (il fait foi) ; sinon complète core/.env (remplace la ligne
    si elle existe). L'environnement du Core suit dans les deux cas."""
    from jarvis_core.socle.config import config

    if config.set_env(valeurs, source="outil pi"):
        return
    lignes = ENV.read_text(encoding="utf-8").splitlines() if ENV.is_file() else []
    for k, v in valeurs.items():
        lignes = [l for l in lignes if not l.startswith(f"{k}=")] + [f"{k}={v}"]
        os.environ[k] = v
    ENV.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    os.chmod(ENV, 0o600)


async def _run(*argv: str, env: dict[str, str] | None = None, stdin: bytes | None = None, timeout: float = 60) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=env)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "délai dépassé"
    return proc.returncode or 0, out.decode(errors="replace")


def _ssh(user: str, hote: str) -> list[str]:
    return ["ssh", "-i", str(CLE), "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=8", f"{user}@{hote}"]


async def _poser_cle(user: str, hote: str, mdp: str) -> tuple[bool, str]:
    """ssh-copy-id avec le mot de passe fourni par SSH_ASKPASS (script temporaire qui lit l'environnement de l'enfant)."""
    if not CLE.exists():
        CLE.parent.mkdir(mode=0o700, exist_ok=True)
        code, out = await _run("ssh-keygen", "-t", "ed25519", "-N", "", "-C", "jarvis-pi", "-f", str(CLE))
        if code:
            return False, f"création de la clé impossible : {out[-200:]}"
    with tempfile.TemporaryDirectory() as d:
        askpass = Path(d) / "askpass"
        askpass.write_text('#!/bin/sh\nprintf "%s\\n" "$JARVIS_PI_MDP"\n', encoding="utf-8")
        askpass.chmod(0o700)
        env = {**os.environ, "SSH_ASKPASS": str(askpass), "SSH_ASKPASS_REQUIRE": "force", "DISPLAY": os.environ.get("DISPLAY", ":0"),
               "JARVIS_PI_MDP": mdp}
        code, out = await _run("ssh-copy-id", "-i", f"{CLE}.pub", "-o", "StrictHostKeyChecking=accept-new",
                               "-o", "ConnectTimeout=8", f"{user}@{hote}", env=env, timeout=45)
        env["JARVIS_PI_MDP"] = ""
    if code:
        raison = "mot de passe refusé par le Pi" if "Permission denied" in out else out.strip().splitlines()[-1][:160] if out.strip() else f"code {code}"
        return False, raison
    code, out = await _run(*_ssh(user, hote), "hostname", timeout=20)
    return (code == 0, out.strip() if code == 0 else f"la clé est posée mais la connexion échoue : {out[-160:]}")


@tool(
    "pi",
    "Le Pi du salon (déploiement du satellite-salon). action cle = poser la clé SSH de Jarvis sur le Pi : `user` (son "
    "utilisateur) et `host` (son adresse) ; le propriétaire tape le mot de passe DU PI dans la fenêtre de l'interface "
    "(une seule fois), ensuite plus jamais. Fais-le dès que la connexion par clé est refusée (« Permission denied »). "
    "action commande = une commande sur le Pi par la clé (lecture libre ; une commande qui modifie demande le visage "
    "du propriétaire puis son accord : le 1er appel dit quoi faire, rappelle avec la même commande) ; action sudo = une commande en sudo sur le Pi (installation) : "
    "le mot de passe du Pi est redemandé dans la fenêtre ; action copier = copier ~/Projects/<project> sur le Pi (dans "
    "`dest`, défaut ~/<project>). Ne demande JAMAIS le mot de passe à voix haute ni dans le chat : seulement la fenêtre.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["cle", "commande", "sudo", "copier"]},
        "user": {"type": "string"}, "host": {"type": "string"}, "command": {"type": "string"},
        "project": {"type": "string"}, "dest": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def pi(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite import pwgate

    if _child():
        return _text("c'est un enfant qui parle : le Pi attendra papa ou maman.", error=True)
    action = a["action"]
    hote0, user0 = _cfg()
    hote, user = str(a.get("host") or hote0).strip(), str(a.get("user") or user0).strip()
    if not _HOTE.match(hote or "-") or not _USER.match(user or "-"):
        return _text("il me faut l'utilisateur et l'adresse du Pi (user, host)", error=True)
    if action == "cle":
        mdp = await pwgate.saisir(f"Mot de passe du Pi ({user}) : il sert une seule fois, à y déposer la clé de Jarvis.",
                                  title="Pi du salon")
        if not mdp:
            return _text("pas de mot de passe saisi : rien n'a été fait", error=True)
        try:
            ok, info = await _poser_cle(user, hote, mdp)
        finally:
            mdp = ""
        if not ok:
            return _text(f"clé non posée : {info}", error=True)
        _ecrire_env({"JARVIS_PI_SSH_HOST": hote, "JARVIS_PI_SSH_USER": user, "JARVIS_PI_SSH_KEY": str(CLE)})
        return _text(f"clé posée et vérifiée : connexion au Pi « {info} » sans mot de passe désormais")
    if not CLE.exists() or not (hote0 and user0):
        return _text("l'accès au Pi n'est pas encore configuré : action cle d'abord (utilisateur et adresse du Pi)", error=True)
    if action == "commande":
        cmd = str(a.get("command") or "").strip()
        if not cmd:
            return _text("commande manquante", error=True)
        from jarvis_core.socle.securite import command_impact
        from jarvis_core.socle.securite import critique

        # Une commande sur une autre machine : la lecture évidente passe ; le reste est critique (visage + accord).
        niveau, raisons = command_impact.classify(cmd)
        command_impact.log("pi", cmd, niveau, raisons, {"hote": hote})
        if niveau != command_impact.LECTURE and (refus := critique.exiger(
                "pi_commande", user, hote, cmd, what=f"la commande « {cmd[:160]} » sur le Pi ({', '.join(raisons) or niveau})")):
            return _text(refus)
        code, out = await _run(*_ssh(user, hote), cmd, timeout=120)
        return _text(f"code {code}\n{out[-3500:]}", error=code != 0)
    if action == "sudo":
        cmd = str(a.get("command") or "").strip()
        if not cmd:
            return _text("commande manquante", error=True)
        mdp = await pwgate.saisir(f"Mot de passe du Pi ({user}) pour : sudo {cmd[:120]}", title="Pi du salon · sudo")
        if not mdp:
            return _text("pas de mot de passe saisi : rien n'a été lancé", error=True)
        try:
            code, out = await _run(*_ssh(user, hote), f"sudo -S -p '' bash -lc {shlex.quote(cmd)}",
                                   stdin=(mdp + "\n").encode(), timeout=900)
        finally:
            mdp = ""
        if "incorrect password" in out or "Sorry, try again" in out:
            return _text("mot de passe du Pi refusé par sudo : rien n'a été lancé", error=True)
        return _text(f"code {code}\n{out[-3500:]}", error=code != 0)
    # copier
    proj = str(a.get("project") or "").strip()
    src = Path.home() / "Projects" / proj
    if not proj or "/" in proj or not src.is_dir():
        return _text(f"pas de projet « {proj} » dans ~/Projects", error=True)
    dest = str(a.get("dest") or f"~/{proj}").strip()
    if not re.fullmatch(r"[~\w./\-]{1,200}", dest) or ".." in dest:
        return _text("destination invalide", error=True)
    code, out = await _run("rsync", "-az", "--delete", "--exclude", ".git", "--exclude", ".venv", "--exclude", "node_modules",
                           "--exclude", "__pycache__", "--exclude", ".agents", "-e", " ".join(shlex.quote(x) for x in _ssh(user, hote)[:-1]),
                           f"{src}/", f"{user}@{hote}:{dest}/", timeout=600)
    return _text(f"copié sur le Pi dans {dest}" if code == 0 else f"copie échouée (code {code}) : {out[-400:]}", error=code != 0)


PI_TOOLS = [pi]

__all__ = ["PI_TOOLS"]
