"""Le lanceur unique de Claude Code (étape 8c) : une seule façon de bâtir la commande, l'environnement et le processus.

Jarvis lance `claude -p` de quatre endroits : l'atelier (`modules/dev/sessions/studio_tools`), l'orchestrateur
(`orchestrateur_tools`) et les deux diagrammes (`modules/dev/projets/dev_tools`, projet ou idée). Ils partagent :

  - la commande : `claude -p <consigne> [flux JSON] --permission-mode acceptEdits --allowedTools <outils> [réglages]` ;
  - l'environnement : sans les secrets de Jarvis (`_claude.claude_env`), sur la clé d'API, ou le compte Claude.ai
    du poste si elle est refusée (`_claude.cle_ou_compte`, 14/12 : « tout sur Claude tant que ça fonctionne ») ;
  - en flux : un groupe de processus à lui (l'arrêt emporte ses enfants), sortie lue ligne à ligne.

Le binaire est passé par l'appelant (`claude_bin()` lu dans SON module) : les tests qui y posent un faux `claude`
continuent de le faire au même endroit. Rien n'est lancé à l'import.

Restent à part, et pourquoi : les missions (`brain/missions.py`, une session Agent SDK, pas la CLI) ; le lecteur web
(`sgai_worker.py`, processus séparé : consigne sur l'entrée standard, réponse en texte, `--permission-mode dontAsk`) ;
Cursor (`connexions/cursor`, une API distante) ; le diagnostic (vérifie seulement que le binaire répond).
"""

from __future__ import annotations

import asyncio
import contextlib
import subprocess
from collections.abc import Sequence
from pathlib import Path

from jarvis_core.socle.moteur._claude import claude_env, cle_ou_compte, setting_args

PERMISSION = "acceptEdits"
FLUX = ("--output-format", "stream-json", "--verbose")
LIMITE_LIGNE = 2**22  # une ligne de flux JSON peut être longue (un fichier lu en entier)


def commande(
    binaire: str,
    consigne: str,
    outils: str,
    *,
    reglages: Sequence[str] = (),
    flux: bool = False,
    permission: str = PERMISSION,
    interdits: str = "",
) -> list[str]:
    """La ligne de commande de Claude Code, dans l'ordre exact que chaque lanceur utilisait. `permission` et
    `interdits` (`--disallowedTools`, ex. une relecture en lecture seule) : au choix de l'appelant ; sans eux, la ligne
    d'avant, à l'octet près."""
    return [
        binaire,
        "-p",
        consigne,
        *(FLUX if flux else ()),
        "--permission-mode",
        permission,
        "--allowedTools",
        outils,
        *(("--disallowedTools", interdits) if interdits else ()),
        *reglages,
    ]


def environnement(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environnement minimal + `extra` (ex. interdiction de pousser), puis la clé d'API ou le compte, qui l'emporte."""
    return claude_env({**(extra or {}), **cle_ou_compte()})


def executer(cmd: list[str], cwd: Path, timeout: float, *, extra_env: dict[str, str] | None = None) -> None:
    """Bloquant, sortie ignorée (le résultat est lu dans les fichiers produits). Au-delà du délai : on rend la main."""
    with contextlib.suppress(subprocess.TimeoutExpired):
        subprocess.run(
            cmd,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            env=environnement(extra_env),
        )


async def lancer_flux(
    binaire: str,
    consigne: str,
    outils: str,
    cwd: Path,
    *,
    extra_env: dict[str, str] | None = None,
    permission: str = PERMISSION,
    interdits: str = "",
) -> asyncio.subprocess.Process:
    """Claude Code en flux JSON, dans `cwd`, dans un groupe de processus à lui (marqué `_jarvis_group`). Les réglages
    d'un dépôt étranger sont ignorés (`setting_args`)."""
    reglages = await asyncio.to_thread(setting_args, cwd)
    env = await asyncio.to_thread(environnement, extra_env)  # la clé peut être testée sur le réseau
    proc = await asyncio.create_subprocess_exec(
        *commande(binaire, consigne, outils, reglages=reglages, flux=True, permission=permission, interdits=interdits),
        cwd=cwd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        limit=LIMITE_LIGNE,
        env=env,
        start_new_session=True,
    )
    proc._jarvis_group = True  # type: ignore[attr-defined]
    return proc


__all__ = ["FLUX", "PERMISSION", "commande", "environnement", "executer", "lancer_flux"]
