"""Garde-fou des commits : un vrai dépôt git temporaire, le vrai crochet posé par `installer`, un vrai `git commit`."""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from jarvis_core.modules.dev.projets import chemins_sensibles as G


def git(d: Path, *a: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=d, capture_output=True, text=True)


def main() -> None:
    for c in (".env", "core/.env", ".env.local", "prod.env", "id_ed25519", "cle.pem", "tls.key", "coffre.kdbx",
              "credentials.json", "home/.ssh/config", "secrets.yaml"):
        assert G.sensible(c), c
    for c in (".env.example", ".env.sample", "id_ed25519.pub", "README.md", "src/env.py", "keys.py", "monkey.txt"):
        assert not G.sensible(c), c

    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        git(d, "init", "-q", "-b", "main")
        assert G.installer(d) == "posé"
        assert G.installer(d) == "déjà là"
        crochet = d / ".git" / "hooks" / "pre-commit"
        assert G.MARQUE in crochet.read_text()

        (d / "README.md").write_text("x")
        (d / ".env.example").write_text("CLE=\n")
        git(d, "add", "-A")
        r = git(d, "commit", "-q", "-m", "permis")
        assert r.returncode == 0, r.stderr

        (d / ".env").write_text("CLE=factice\n")
        git(d, "add", "-A")
        r = git(d, "commit", "-q", "-m", "refusé")
        assert r.returncode != 0 and ".env" in r.stderr, r.stderr
        git(d, "rm", "-q", "--cached", ".env")
        (d / "a.txt").write_text("a")
        git(d, "add", "a.txt")
        assert git(d, "commit", "-q", "-m", "repris").returncode == 0

        # un worktree partage le crochet du dépôt principal
        git(d, "worktree", "add", "-q", "-b", "agent", str(d / "wt"))
        (d / "wt" / "id_rsa").write_text("faux")
        git(d / "wt", "add", "id_rsa")
        assert git(d / "wt", "commit", "-q", "-m", "x").returncode != 0

        # un crochet étranger n'est jamais remplacé
        crochet.write_text("#!/bin/sh\nexit 0\n")
        assert G.installer(d) == "crochet existant gardé"
    print("chemins_sensibles OK")


if __name__ == "__main__":
    main()
