"""Accès au Pi du salon (12/10) : clé posée avec le mot de passe tapé dans la fenêtre, sudo distant — sans vrai Pi.

    cd core && .venv/bin/python -m jarvis_core.tests pi
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

from jarvis_core.modules.satellites.satellite_salon import pi_tools as P
from jarvis_core.socle.securite import pwgate

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    # JAMAIS la vraie configuration : sans ceci, l'outil écrivait l'hôte et la clé (de ce dossier temporaire) dans
    # ~/.config/jarvis/jarvis.toml, et le Core ne trouvait plus la clé du Pi (4/11). Fichier absent → chemin core/.env.
    os.environ["JARVIS_CONFIG"] = str(tmp / "jarvis.toml")
    P.ENV, P.CLE = tmp / ".env", tmp / "jarvis_pi_ed25519"
    P.ENV.write_text("JARVIS_AUTRE=1\n")
    for k in ("JARVIS_PI_SSH_HOST", "JARVIS_PI_SSH_USER", "JARVIS_PI_SSH_KEY"):
        os.environ.pop(k, None)
    appels: list[dict] = []
    MDP = "S3cret-du-pi"

    async def faux_run(*argv, env=None, stdin=None, timeout=60):
        appels.append({"argv": list(argv), "env_mdp": (env or {}).get("JARVIS_PI_MDP"), "stdin": stdin})
        if argv[0] == "ssh-keygen":
            P.CLE.write_text("clé"); Path(f"{P.CLE}.pub").write_text("pub")
        return (0, "salon-pi\n")

    saisies = iter([MDP, "", MDP])

    async def fausse_saisie(reason, title, timeout=180):
        return next(saisies)

    real = (P._run, pwgate.saisir)
    P._run, pwgate.saisir = faux_run, fausse_saisie
    try:
        r = asyncio.run(P.pi.handler({"action": "cle", "user": "jarvis", "host": "192.0.2.27"}))
        txt = r["content"][0]["text"]
        check("clé posée et vérifiée", not r.get("is_error") and "salon-pi" in txt, txt)
        copie = next(a for a in appels if a["argv"][0] == "ssh-copy-id")
        check("le mot de passe passe par l'environnement de ssh-copy-id, jamais en argument",
              copie["env_mdp"] == MDP and all(MDP not in x for a in appels for x in a["argv"]))
        env = P.ENV.read_text()
        check("core/.env complété (hôte, utilisateur, clé), le reste gardé", "JARVIS_PI_SSH_USER=jarvis" in env
              and "JARVIS_PI_SSH_KEY=" in env and "JARVIS_AUTRE=1" in env and oct(P.ENV.stat().st_mode)[-3:] == "600")
        n = len(appels)
        r = asyncio.run(P.pi.handler({"action": "sudo", "command": "deploy/installer.sh --oui"}))
        check("refus de saisie → rien n'est lancé", r.get("is_error") and len(appels) == n)
        r = asyncio.run(P.pi.handler({"action": "sudo", "command": "deploy/installer.sh --oui"}))
        s = appels[-1]
        check("sudo distant : mot de passe par l'entrée standard seulement", s["stdin"] == (MDP + "\n").encode()
              and all(MDP not in x for x in s["argv"]) and "sudo -S" in s["argv"][-1], str(s["argv"][-1]))
        r = asyncio.run(P.pi.handler({"action": "copier", "project": "../etc"}))
        check("copie : projet hors de ~/Projects refusé", r.get("is_error"))
        r = asyncio.run(P.pi.handler({"action": "cle", "user": "root; rm -rf /", "host": "x"}))
        check("utilisateur ou hôte invalide refusé", r.get("is_error"))
    finally:
        P._run, pwgate.saisir = real
        for k in ("JARVIS_PI_SSH_HOST", "JARVIS_PI_SSH_USER", "JARVIS_PI_SSH_KEY"):
            os.environ.pop(k, None)

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
