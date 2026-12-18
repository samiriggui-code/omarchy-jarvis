"""Lancer Claude Code (atelier, diagrammes) sans lui confier les secrets de Jarvis.

Le Core charge core/.env dans son environnement (clés ElevenLabs, Home Assistant,
Plex, iLO, Gmail, VPS…). Un sous-processus en hérite par défaut, et avec lui tout ce
que Claude Code lance : `npm install` d'un dépôt cloné, scripts de test, etc. Ici,
seules passent les variables utiles à une session de développement.

Un dépôt qui n'appartient pas au propriétaire (cloné depuis GitHub) peut contenir un
`.claude/settings.json` (hooks = commandes exécutées) : Claude Code n'y charge alors
que les réglages de l'utilisateur.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

# Variables transmises telles quelles (nom exact ou préfixe terminé par « _ »).
_PASS = (
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "TZ", "TMPDIR", "EDITOR",
    "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
    # Pas ANTHROPIC_API_KEY : les tests et commandes de projet ne l'ont pas ; Claude Code la reçoit par sur_la_cle().
    "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
    "LC_", "XDG_", "MISE_", "CLAUDE_CODE_", "CLAUDE_CONFIG_DIR",
)


def sur_la_cle() -> dict[str, str]:
    """À poser dans l'``env`` de TOUT Claude Code lancé par Jarvis : la clé d'API, jamais le forfait du poste (6/11, Samir
    garde le forfait pour le développement). Sans clé, une valeur factice : la CLI échoue en 401 au lieu de retomber en
    silence sur la connexion du compte. Pas de CLAUDE_CODE_SUBPROCESS_ENV_SCRUB : il sème des fichiers vides (package.json,
    .env…) dans le dossier de travail et fait échouer les builds (6/11) ; ce que Claude Code lance voit donc la clé."""
    return {"ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", "").strip() or "sans-cle-api",
            "ANTHROPIC_AUTH_TOKEN": "", "CLAUDE_CODE_OAUTH_TOKEN": ""}


def sur_le_compte() -> dict[str, str]:
    """Le maillon « claude » du cerveau (11/12, Samir) : le compte Claude.ai connecté sur ce poste, la relève quand la
    clé d'API ne répond pas (401, crédit épuisé). La clé est vidée pour que la CLI prenne ~/.claude/.credentials.json."""
    return {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": "", "CLAUDE_CODE_OAUTH_TOKEN": ""}


_VERDICT_CLE: dict[str, tuple[float, bool]] = {}     # clé (empreinte) → (heure du test, refusée)
_PAUSE_CLE = 1800.0                                 # la clé refusée est retestée au bout de 30 min, comme dans la chaîne


def _cle_refusee(cle: str) -> bool:
    """La clé d'API est-elle refusée (401/403) ? Test gratuit (liste des modèles), gardé 30 min. Réseau en panne ou
    autre erreur : on ne conclut pas au refus (la clé reste utilisée)."""
    import hashlib
    import time
    import urllib.error
    import urllib.request

    emp = hashlib.sha256(cle.encode()).hexdigest()[:16]
    vu = _VERDICT_CLE.get(emp)
    if vu and time.monotonic() - vu[0] < _PAUSE_CLE:
        return vu[1]
    req = urllib.request.Request("https://api.anthropic.com/v1/models?limit=1",
                                 headers={"x-api-key": cle, "anthropic-version": "2023-06-01"})
    try:
        urllib.request.urlopen(req, timeout=8).close()
        refusee = False
    except urllib.error.HTTPError as e:
        refusee = e.code in (401, 403)
    except (OSError, ValueError):
        return False
    _VERDICT_CLE[emp] = (time.monotonic(), refusee)
    return refusee


def cle_ou_compte() -> dict[str, str]:
    """Missions et artefacts (11/12, Samir) : la clé d'API si elle répond, sinon le compte Claude.ai du poste."""
    cle = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if cle and not _cle_refusee(cle):
        return sur_la_cle()
    import logging

    logging.getLogger("jarvis.moteur").info("clé d'API %s : relève par le compte Claude.ai",
                                            "refusée" if cle else "absente")
    return sur_le_compte()


def claude_bin() -> str:
    return shutil.which("claude") or str(Path.home() / ".local/share/mise/installs/claude/latest/claude")


def claude_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Environnement minimal ; JARVIS_CLAUDE_ENV_PASS (noms séparés par des virgules) en ajoute."""
    more = {n.strip() for n in os.environ.get("JARVIS_CLAUDE_ENV_PASS", "").split(",") if n.strip()}
    env = {k: v for k, v in os.environ.items()
           if k in more or any(k == p or (p.endswith("_") and k.startswith(p)) for p in _PASS)}
    return env | (extra or {})


def trusted_repo(folder: Path) -> bool:
    """Projet du propriétaire : sans dépôt distant (créé ici) ou hébergé sur son compte GitHub."""
    from jarvis_core.socle.config.foyer import github_owner

    owner = (os.environ.get("JARVIS_GITHUB_OWNER") or github_owner()).strip().lower()
    try:
        url = subprocess.run(["git", "-C", str(folder), "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=5).stdout.strip().lower()
    except (OSError, subprocess.SubprocessError):
        return False
    if not url:
        return True
    return bool(owner) and re.search(rf"github\.com[/:]{re.escape(owner)}/", url) is not None


def setting_args(folder: Path) -> list[str]:
    """Dépôt étranger : ni `.claude/settings*.json` ni CLAUDE.md du dépôt, seulement les réglages de l'utilisateur."""
    return [] if trusted_repo(folder) else ["--setting-sources=user"]
