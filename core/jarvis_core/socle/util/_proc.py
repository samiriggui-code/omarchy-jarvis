"""Petits utilitaires partagés par les outils bureau (sous-processus bornés)."""
from __future__ import annotations

import asyncio
from typing import Any


def _child() -> bool:
    """Un enfant (moins de 13 ans) parle, OU Jarvis dialogue avec une autre IA : les actions sensibles sont refusées."""
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.brain import ai_dialogue

    if ai_dialogue.active() and not ai_dialogue.sharing():
        return True        # dialogue avec une autre IA : ses paroles ne commandent aucune action, sauf collaboration autorisée par samir
    from jarvis_core.voice import speaker_id

    v = speaker_id.identite()         # un « oui » trop court reste celui de l'enfant qui parlait
    if v.status == "connu":
        return not v.adult            # la voix reconnue décide : « c'est papa qui parle » ne change rien
    sp = personas.active_speaker()
    return bool(sp and sp.get("age") is not None and sp["age"] < ADULT_AGE)


def _voix_inconnue() -> bool:
    """Reconnaissance de la voix active, et Jarvis n'a pas reconnu qui parle (inconnu, ambigu, moteur en erreur…)."""
    from jarvis_core.voice import speaker_id

    return speaker_id.identite().status not in ("connu", "inactif")


ADULT_AGE = 13          # en dessous : enfant (verrou des actions) ; même seuil pour l'empreinte vocale


def _text(msg: str, *, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error:
        out["is_error"] = True
    return out


async def _run(*argv: str, timeout: float = 20.0, limit: int = 2000) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "timeout"
    return proc.returncode or 0, out.decode(errors="replace")[-limit:]


def _spawn(*argv: str) -> None:
    """Lance une appli détachée de Jarvis (survit à un redémarrage du Core).

    Une nouvelle session ne suffit pas : systemd tue tout le groupe du service au redémarrage. L'appli part
    donc dans sa propre unité (scope systemd), hors du service jarvis-core."""
    import shutil
    import subprocess

    import os

    cmd = list(argv)
    if shutil.which("systemd-run"):
        cmd = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--", *cmd]
    # Hérité d'un VS Code (Core lancé depuis son terminal), ELECTRON_RUN_AS_NODE transforme Obsidian, VS Code & co en
    # simple Node.js : ils plantent au démarrage. Une appli lancée par Jarvis ne l'hérite jamais.
    env = {k: v for k, v in os.environ.items() if k != "ELECTRON_RUN_AS_NODE"}
    subprocess.Popen(  # noqa: S603
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
