"""Connexion Freebox : l'API de la box (session ouverte avec la clé de l'application « Home Assistant », relue à
chaque fois dans le stockage de Home Assistant ; jamais affichée, jamais dite). La box est jointe en local
(mafreebox.freebox.fr). Le client seul : l'outil `freebox` (programme télé, téléchargements, chaînes par ADB) reste
dans `modules/maison/cinema/freebox_tools.py`.
"""

from __future__ import annotations

import glob
import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib import error, request

URL = (os.environ.get("JARVIS_FREEBOX_URL") or "http://mafreebox.freebox.fr").rstrip("/") + "/api/v8"
CLES = os.environ.get("JARVIS_FREEBOX_TOKEN_FILE") or "/opt/jarvis/homeassistant/config/.storage/freebox/*.conf"
APP_ID = "hass"

_session: tuple[float, str] | None = None


class FreeboxErreur(RuntimeError):
    pass


def _appel(chemin: str, data: Any = None, jeton: str | None = None, methode: str | None = None) -> Any:
    h = {"Content-Type": "application/json"}
    if jeton:
        h["X-Fbx-App-Auth"] = jeton
    req = request.Request(
        URL + chemin, data=None if data is None else json.dumps(data).encode(), headers=h, method=methode
    )
    try:
        with request.urlopen(req, timeout=12) as r:
            rep = json.load(r)
    except error.HTTPError as exc:
        rep = json.load(exc)
    except OSError as exc:
        raise FreeboxErreur(f"box injoignable ({type(exc).__name__})") from exc
    if not rep.get("success"):
        raise FreeboxErreur(rep.get("msg") or rep.get("error_code") or "refusé par la box")
    return rep.get("result")


def _jeton() -> str:
    """Session ouverte avec la clé de l'application (réutilisée 10 minutes)."""
    global _session
    if _session and time.monotonic() - _session[0] < 600:
        return _session[1]
    fichiers = sorted(glob.glob(CLES))
    if not fichiers:
        raise FreeboxErreur("clé de la box introuvable (Home Assistant n'est pas enregistré sur la Freebox)")
    with open(fichiers[0]) as f:
        cle = json.load(f)["app_token"]
    defi = _appel("/login/")["challenge"]
    jeton = _appel(
        "/login/session/",
        {"app_id": APP_ID, "password": hmac.new(cle.encode(), defi.encode(), hashlib.sha1).hexdigest()},
    )["session_token"]
    _session = (time.monotonic(), jeton)
    return jeton


def _api(chemin: str, data: Any = None, methode: str | None = None) -> Any:
    global _session
    try:
        return _appel(chemin, data, _jeton(), methode)
    except FreeboxErreur:
        _session = None  # session expirée : une seule nouvelle tentative
        return _appel(chemin, data, _jeton(), methode)
