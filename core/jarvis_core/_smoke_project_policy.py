"""Smoke — projets protégés : branche, contrôle du diff, accord de déploiement, mode protégé de l'atelier.

Sans réseau, sans VPS, sans Claude Code (dépôts git jetables dans un dossier temporaire).

    python -m jarvis_core._smoke_project_policy
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _diff(path: str, *added: str) -> str:
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n"
            + "".join(f"+{l}\n" for l in added))


def test_a_projects() -> None:
    from jarvis_core.socle.securite import project_policy as pp

    for name in ("304NotModified", "304notmodified", "IchiVol", "gsms-platform", "gsms-nouveau", "RestaurantOS"):
        assert pp.is_protected(name), name
    assert not pp.is_protected("jarvis-os-linux")
    assert pp.policy("gsms-nouveau").client and not pp.policy("IchiVol").client
    assert pp.work_branch("Ajouter une source officielle aux impôts !") == "jarvis/ajouter-une-source-officielle-aux-impots"
    assert pp.work_branch("???") == "jarvis/amelioration"
    print("  ✓ projets protégés et nom de branche")


def test_b_diff() -> None:
    from jarvis_core.socle.securite import project_policy as pp

    ok = pp.check_diff("304NotModified", _diff("app/config.py", 'OFFICIAL_SOURCES["impots"] = ("gouv.fr",)'))
    assert ok.ok and not ok.flags, ok
    for path, line in (("app/config.py", "PRICE_PER_REQUEST_EUR = 0.01"),
                       ("app/config.py", "SERVICE_DAILY_CAP_EUR = 50"),
                       ("app/main.py", "if token == ADMIN_TOKEN:"),
                       ("deploy/install.sh", "echo"),
                       (".env", "X=1"),
                       ("deploy/traefik.yaml", "rule: PathPrefix(`/internal`)"),
                       ("app/x.py", 'api_key = "sk-ant-abcdefghijklmnop"')):
        rep = pp.check_diff("304NotModified", _diff(path, line))
        assert not rep.ok, (path, line)
    assert pp.check_diff("IchiVol", _diff(".env.example", "KEY=")).ok
    rep = pp.check_diff("304NotModified", _diff("app/admin_auth.py", "def verify_password(p): ..."))
    assert rep.ok and "authentification" in rep.flags, rep
    assert pp.pr_banner(rep.flags).startswith("> ⚠️") and pp.pr_banner([]) == ""
    print("  ✓ contrôle du diff (interdits et signalements)")


def test_c_deploy_consent() -> None:
    from jarvis_core.socle.securite import project_policy as pp

    pp.heard("je confirme le déploiement d'IchiVol")            # AVANT la demande : ne compte pas
    pp.ask_deploy("ichivol", "abc")
    assert not pp.confirmed_by_owner("ichivol", "abc")
    pp.heard("oui")
    assert not pp.confirmed_by_owner("ichivol", "abc")
    pp.heard("Je confirme le déploiement d'IchiVol")
    assert not pp.confirmed_by_owner("ichivol", "autre-commit")  # un autre commit : non
    assert pp.confirmed_by_owner("ichivol", "abc")
    assert not pp.confirmed_by_owner("ichivol", "abc")            # une seule fois
    print("  ✓ accord de déploiement : parole, après la demande, ce commit, une fois")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def test_diff_prefixes() -> None:
    """Un git configuré en diff.mnemonicPrefix (c/ i/ w/) ne doit pas rendre le contrôle du diff aveugle."""
    from jarvis_core.socle.securite import project_policy as pp

    mnemonic = "diff --git c/.env i/.env\nnew file mode 100644\n--- /dev/null\n+++ i/.env\n@@ -0,0 +1 @@\n+SECRET=1\n"
    assert not pp.check_diff("IchiVol", mnemonic).ok, "préfixes mnémoniques : .env non vu"
    assert not pp.check_diff("IchiVol", "n'importe quoi qui n'est pas un diff\n+x\n").ok, "diff illisible : doit bloquer"
    assert pp.check_diff("IchiVol", "").ok
    print("  ✓ diff illisible ou à préfixes c/ i/ : bloqué, jamais « rien vu »")


def test_d_studio_protected() -> None:
    from jarvis_core.modules.dev.sessions import studio_tools as st

    assert "Bash(git:*)" not in st._ALLOWED_PROTECTED and "Bash(docker:*)" not in st._ALLOWED_PROTECTED
    assert "Bash(python:*)" in st._ALLOWED_PROTECTED

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        origin, work = root / "origin.git", root / "IchiVol"
        _git(root, "init", "-q", "--bare", "-b", "main", str(origin))
        _git(root, "clone", "-q", str(origin), str(work))
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            _git(work, "config", k, v)
        (work / "app.py").write_text("x = 1\n")
        _git(work, "add", "-A")
        _git(work, "commit", "-q", "-m", "base")
        _git(work, "push", "-q", "origin", "main")
        _git(work, "remote", "set-head", "origin", "main")

        st.PROJECTS = root
        ch = st.Chantier("IchiVol", "task", "Corriger le calcul")
        ch.push = lambda *a, **k: None  # type: ignore[method-assign]

        async def run() -> None:
            ch.protected = await st._protected_branch(work, "Corriger le calcul")
            assert ch.protected[0] == "jarvis/corriger-le-calcul"
            assert _git(work, "rev-parse", "--abbrev-ref", "HEAD").strip() == "jarvis/corriger-le-calcul"
            (work / "app.py").write_text("x = 2\n")
            ok, note = await st._protected_finish("IchiVol", ch, "Corriger le calcul")
            assert ok, note
            assert _git(work, "log", "-1", "--format=%s").strip() == "base"              # rien commité sans accord
            assert "Je commite ?" in note and "IchiVol" in st._A_COMMITER
            from jarvis_core.socle.securite import owner_gate

            sortie = await st.studio.handler({"action": "commit", "name": "IchiVol"})     # sans « oui » : refus
            assert "RIEN N'EST FAIT" in json.dumps(sortie, ensure_ascii=False), sortie
            assert _git(work, "log", "-1", "--format=%s").strip() == "base"
            owner_gate.heard("oui")                                                       # le propriétaire répond
            sortie = await st.studio.handler({"action": "commit", "name": "IchiVol"})
            assert "après ton accord" in json.dumps(sortie, ensure_ascii=False), sortie
            assert _git(work, "log", "-1", "--format=%s").strip() == "jarvis : Corriger le calcul"
            assert _git(work, "rev-parse", "main") != _git(work, "rev-parse", "HEAD")   # main intact
            (work / "app.py").write_text("x = 3\n")                                       # changé après vérification
            ok, note = await st._protected_finish("IchiVol", ch, "Encore un calcul")
            assert ok, note
            (work / "app.py").write_text("x = 4\n")
            owner_gate.heard("oui")
            sortie = await st.studio.handler({"action": "commit", "name": "IchiVol"})
            assert "a changé depuis les vérifications" in json.dumps(sortie, ensure_ascii=False), sortie
            assert _git(work, "log", "-1", "--format=%s").strip() == "jarvis : Corriger le calcul"
            _git(work, "checkout", "-q", "--", "app.py")
            (work / ".env").write_text("SECRET=1\n")                                       # interdit
            ok, note = await st._protected_finish("IchiVol", ch, "Encore")
            assert not ok and ".env" in note, note
            assert "?? .env" in _git(work, "status", "--porcelain")                       # rien commité
            try:
                await st._protected_branch(work, "autre")                                 # dossier pas propre
                raise AssertionError("aurait dû refuser")
            except RuntimeError:
                pass

        asyncio.run(run())
    print("  ✓ atelier protégé : branche jarvis/…, commit seulement après le oui (et pour ce diff), main intact, .env refusé")


if __name__ == "__main__":
    import os

    os.environ.setdefault("HOME", tempfile.gettempdir())
    print("smoke project_policy")
    test_a_projects()
    test_b_diff()
    test_c_deploy_consent()
    test_diff_prefixes()
    test_d_studio_protected()
    print("OK")
