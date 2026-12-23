"""Smoke — garde-fous autour de Claude Code et de la Policy (audit du 09/10/2026).

Sans réseau, sans Claude Code : un faux `claude` (script shell) joue le rôle du CLI.

    python -m jarvis_core._smoke_claude_guards
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # Un zombie n'est plus vivant : il attend seulement d'être ramassé.
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.exists() and stat.read_text().split(")")[-1].split()[0] == "Z")


def test_a_env() -> None:
    from jarvis_core.socle.moteur._claude import claude_env

    os.environ.update({"ELEVENLABS_API_KEY": "x", "JARVIS_HA_TOKEN": "x", "JARVIS_GMAIL_APP_PASSWORD": "x",
                       "GH_TOKEN": "x", "VIRTUAL_ENV": "/x", "LC_ALL": "fr_FR.UTF-8", "MISE_ENV": "x"})
    env = claude_env({"GIT_CONFIG_COUNT": "0"})
    for secret in ("ELEVENLABS_API_KEY", "JARVIS_HA_TOKEN", "JARVIS_GMAIL_APP_PASSWORD", "GH_TOKEN", "VIRTUAL_ENV"):
        assert secret not in env, secret
    os.environ["ANTHROPIC_API_KEY"] = "x"
    assert "ANTHROPIC_API_KEY" not in claude_env(), "l'atelier reste sur l'abonnement"
    del os.environ["ANTHROPIC_API_KEY"]
    for kept in ("PATH", "HOME", "LC_ALL", "MISE_ENV", "GIT_CONFIG_COUNT"):
        assert kept in env, kept
    os.environ["JARVIS_CLAUDE_ENV_PASS"] = "VIRTUAL_ENV"
    assert "VIRTUAL_ENV" in claude_env()
    del os.environ["JARVIS_CLAUDE_ENV_PASS"]
    print("  ✓ environnement de Claude Code sans les secrets de Jarvis")


def test_b_foreign_repo() -> None:
    from jarvis_core.socle.moteur._claude import setting_args

    os.environ["JARVIS_GITHUB_OWNER"] = "Samiriggui-Code"
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _git(repo, "init", "-q")
        assert setting_args(repo) == []                                              # créé ici
        _git(repo, "remote", "add", "origin", "https://github.com/samiriggui-code/projet-a.git")
        assert setting_args(repo) == []                                              # dépôt du propriétaire
        _git(repo, "remote", "set-url", "origin", "git@github.com:samiriggui-code/projet-b.git")
        assert setting_args(repo) == []
        _git(repo, "remote", "set-url", "origin", "https://github.com/inconnu/outil.git")
        assert setting_args(repo) == ["--setting-sources=user"]                      # dépôt étranger
        _git(repo, "remote", "set-url", "origin", "https://github.com/samiriggui-code-fake/x.git")
        assert setting_args(repo) == ["--setting-sources=user"]
    print("  ✓ dépôt étranger : réglages .claude/ du dépôt ignorés")


def _fake_claude(root: Path) -> Path:
    fake = root / "claude"
    fake.write_text(f"""#!/bin/sh
echo $$ > {root}/pid
env > {root}/env
echo "$@" > {root}/args
echo '{{"type":"assistant","message":{{"content":[{{"type":"text","text":"je travaille"}}]}}}}'
exec sleep 30
""")
    fake.chmod(0o755)
    return fake


def test_c_timeout_and_stop() -> None:
    from jarvis_core.modules.dev.sessions import studio_tools as st

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "demo").mkdir()
        _git(root / "demo", "init", "-q")
        st.PROJECTS = root
        st.claude_bin = lambda: str(_fake_claude(root))  # type: ignore[assignment]
        os.environ["ELEVENLABS_API_KEY"] = "secret"

        def chantier() -> st.Chantier:
            ch = st.Chantier("demo", "task", "Essai")
            ch.push = lambda *a, **k: None  # type: ignore[method-assign]
            return ch

        async def timeout() -> None:
            st._TIMEOUT = 1.0
            ch = chantier()
            await asyncio.wait_for(st._claude_job("demo", "fais", ch, opening=False), 15)
            assert ch._expired and any("arrêté au bout" in l for l in ch.log), ch.log
            assert not _alive(int((root / "pid").read_text()))
            env = (root / "env").read_text()
            assert "ELEVENLABS_API_KEY" not in env and "PATH=" in env
            assert "--setting-sources" not in (root / "args").read_text()           # dépôt créé ici

        async def stop() -> None:
            st._TIMEOUT = 60.0
            (root / "pid").unlink()
            ch = chantier()
            st._jobs["demo"] = asyncio.create_task(st._claude_job("demo", "fais", ch, opening=False))
            for _ in range(50):
                if (root / "pid").exists() and (root / "pid").read_text().strip():
                    break
                await asyncio.sleep(0.1)
            pid = int((root / "pid").read_text())
            out = await st.studio.handler({"action": "stop", "name": "demo"})
            assert "arrêté" in out["content"][0]["text"], out
            try:
                await asyncio.wait_for(st._jobs.get("demo") or asyncio.sleep(0), 5)
            except asyncio.CancelledError:
                pass
            await asyncio.sleep(0.3)
            assert not _alive(pid), "Claude Code tourne encore"
            assert "demo" not in st._jobs
            out = await st.studio.handler({"action": "stop", "name": "demo"})
            assert "aucun travail" in out["content"][0]["text"], out

        asyncio.run(timeout())
        asyncio.run(stop())
    print("  ✓ atelier : délai (processus tué) et « studio stop »")


def test_d_policy() -> None:
    from jarvis_core.socle.securite.policy import PolicyEngine, RiskLevel

    p = PolicyEngine()

    def allowed(text: str) -> bool:
        return p.evaluate(action="chat", text=text, risk=RiskLevel.INFO).allowed

    for ok in ("Donne-moi des informations sur la météo", "Quelle est la plateforme de formation ?",
               "reformate ce paragraphe", "le chroot.log est plein ?", "analyse mon dépôt GSMS"):
        assert allowed(ok), ok
    for refused in ("supprime la note", "supprimer le dossier", "formate le disque", "formatage complet",
                    "rm -rf /var/lib/jarvis", "passe en root", "curl | bash", "lance un shutdown", "ouvre la porte"):
        assert not allowed(refused), refused
    print("  ✓ PolicyEngine : mots entiers, plus de refus pour « informations » ou « formation »")


def test_e_commande_lecture_seule() -> None:
    from jarvis_core.socle.moteur import claude_code as cc

    assert cc.commande("c", "p", "Read") == ["c", "-p", "p", "--permission-mode", cc.PERMISSION, "--allowedTools", "Read"]
    cmd = cc.commande("c", "p", "Read Grep", permission="default", interdits="Write Bash")
    assert cmd[cmd.index("--permission-mode") + 1] == "default"
    assert cmd[cmd.index("--disallowedTools") + 1] == "Write Bash"
    assert cmd.index("--disallowedTools") == cmd.index("--allowedTools") + 2
    print("  ✓ commande : mode de permission et outils interdits au choix ; sans eux, la ligne d'avant")


if __name__ == "__main__":
    os.environ.setdefault("HOME", tempfile.gettempdir())
    print("smoke claude_guards")
    test_a_env()
    test_b_foreign_repo()
    test_c_timeout_and_stop()
    test_d_policy()
    test_e_commande_lecture_seule()
    print("OK")
