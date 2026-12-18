"""Le lanceur unique de Claude Code (étape 8c) : `socle/moteur/claude_code.py`.

La commande, l'environnement et le processus sont EXACTEMENT ceux que chaque lanceur bâtissait avant (atelier,
orchestrateur, diagrammes) : la référence d'avant est écrite ici en clair. Aucun Claude Code n'est lancé : le
lancement de processus est remplacé par un espion.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.moteur import claude_code as C
from jarvis_core.socle.moteur._claude import claude_env, cle_ou_compte

OUTILS = "Read Glob Grep Write"
SANS_PUSH = {"GIT_TERMINAL_PROMPT": "0", "JARVIS_NO_PUSH": "1"}


def test_commande_en_flux_comme_l_atelier_et_l_orchestrateur() -> None:
    avant = [
        "/bin/claude",
        "-p",
        "fais",
        "--output-format",
        "stream-json",
        "--verbose",
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        OUTILS,
        "--setting-sources=user",
    ]
    assert C.commande("/bin/claude", "fais", OUTILS, reglages=["--setting-sources=user"], flux=True) == avant


def test_commande_bloquante_comme_les_diagrammes() -> None:
    from jarvis_core.modules.dev.projets import dev_tools

    avant = [
        "/bin/claude",
        "-p",
        "dessine",
        "--permission-mode",
        "acceptEdits",
        "--allowedTools",
        "Skill Read Write Edit Glob Grep Bash(node:*) Bash(mkdir:*) Bash(cp:*) Bash(ls:*) Bash(date:*)",
        "--setting-sources=user",
    ]
    assert (
        C.commande("/bin/claude", "dessine", dev_tools._OUTILS_DIAGRAMME, reglages=["--setting-sources=user"]) == avant
    )


def test_environnement_sans_secrets_et_sur_la_cle(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ELEVENLABS_API_KEY", "secret-factice")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "cle-factice")
    from jarvis_core.socle.moteur import _claude

    monkeypatch.setattr(_claude, "_cle_refusee", lambda cle: False)  # sans réseau : la clé factice est tenue pour bonne
    assert C.environnement(SANS_PUSH) == claude_env({**SANS_PUSH, **cle_ou_compte()})
    assert C.environnement() == claude_env(cle_ou_compte())
    env = C.environnement({"ANTHROPIC_API_KEY": "tentative"})
    assert "ELEVENLABS_API_KEY" not in env and env["ANTHROPIC_API_KEY"] == "cle-factice"  # la clé l'emporte


def test_lancer_flux_meme_processus_qu_avant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    vu: dict[str, Any] = {}

    class FauxProc:
        pass

    async def espion(*args: Any, **kw: Any) -> FauxProc:
        vu["args"], vu["kw"] = list(args), kw
        return FauxProc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", espion)
    monkeypatch.setattr(C, "setting_args", lambda dossier: ["--setting-sources=user"])
    proc = asyncio.run(C.lancer_flux("/bin/claude", "fais", OUTILS, tmp_path, extra_env=SANS_PUSH))
    assert vu["args"] == C.commande("/bin/claude", "fais", OUTILS, reglages=["--setting-sources=user"], flux=True)
    assert vu["kw"] == {
        "cwd": tmp_path,
        "stdin": asyncio.subprocess.DEVNULL,
        "stdout": asyncio.subprocess.PIPE,
        "stderr": asyncio.subprocess.STDOUT,
        "limit": 2**22,
        "env": claude_env({**SANS_PUSH, **cle_ou_compte()}),
        "start_new_session": True,
    }
    assert getattr(proc, "_jarvis_group", False) is True  # l'arrêt de l'atelier tue tout le groupe


def test_executer_bloquant_rend_la_main_au_delai(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    vu: dict[str, Any] = {}

    def faux_run(cmd: list[str], **kw: Any) -> None:
        vu["cmd"], vu["kw"] = cmd, kw
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    monkeypatch.setattr(subprocess, "run", faux_run)
    C.executer(["/bin/claude", "-p", "x"], tmp_path, 12)
    assert vu["cmd"] == ["/bin/claude", "-p", "x"]
    assert vu["kw"] == {
        "cwd": tmp_path,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "timeout": 12,
        "env": claude_env(cle_ou_compte()),
    }
