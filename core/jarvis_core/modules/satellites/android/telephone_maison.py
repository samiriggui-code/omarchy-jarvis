"""L'onglet « Maison » de Jarvis sur le téléphone (14/10, cahier des charges §5.2) : la maison d'un coup d'œil, en lecture.

Servi par `telephone.py` (mêmes règles : seul un appareil autorisé du réseau privé entre, par Tailscale) :

  GET /v1/telephone/maison.json           → caméras, télé, Freebox et Internet, machines, sites
  GET /v1/telephone/camera/<id>.jpg       → l'image d'une caméra (« pi-salon » ou une entité camera.* de Home Assistant)
  GET /v1/telephone/affiche/<n>.jpg       → l'affiche Plex de ce qui joue

Tout est en LECTURE : rien ne s'allume, rien ne s'affiche à la maison, aucune fenêtre ne s'ouvre. Les images des caméras
ne passent que par le réseau privé (jamais par ntfy ni par Internet) ; en mode tournage ou caméra masquée
(`privacy.camera_masked`), aucune image ne sort. Chaque source a son délai : une source muette devient « injoignable »
sans retarder les autres.

Sources (déjà dans Jarvis) : Home Assistant (`homeassistant.HomeAssistantAdapter`, `house_tools._home_snapshot` : télés,
Apple TV de la chambre, Freebox, appareils), Plex (`/status/sessions`), le satellite du salon (`satellite.lire`,
`satellite.instantane`), la santé du ProDesk (`brain/sante.py`), le VPS (santé de ntfy et de Headscale), les sites
déployés (`~/.config/jarvis/deployed.json`).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from typing import Any, Awaitable, Callable
from urllib import request

logger = logging.getLogger("jarvis.telephone")

DELAI_S = 8.0
_CAMERA_HA = re.compile(r"^camera\.[a-z0-9_]{1,80}$")
VPS_SANTE = ("https://ntfy.example.com/v1/health", "https://hs.example.com/health")


async def _borne(nom: str, fn: Callable[[], Any], delai: float = DELAI_S) -> Any:
    """Une source, dans un fil, avec son délai : en échec → {"erreur": ...}, jamais d'exception."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(fn), delai)
    except asyncio.TimeoutError:
        return {"erreur": "injoignable (délai dépassé)"}
    except Exception as exc:  # noqa: BLE001
        logger.info("maison · %s : %s", nom, type(exc).__name__)
        return {"erreur": f"injoignable ({type(exc).__name__})"}


def _ha() -> Any:
    from jarvis_core.modules.maison.home_assistant.homeassistant import HomeAssistantAdapter

    ha = HomeAssistantAdapter()
    if not ha.configured:
        raise RuntimeError("Home Assistant non configuré")
    return ha


def _cameras_ha() -> list[dict[str, str]]:
    etats = _ha()._get("/api/states")
    return [{"id": e["entity_id"], "nom": str(e.get("attributes", {}).get("friendly_name") or e["entity_id"]),
             "etat": e.get("state", "")}
            for e in etats if str(e.get("entity_id", "")).startswith("camera.") and e.get("state") != "unavailable"]


def _maison_ha() -> dict[str, Any]:
    from jarvis_core.modules.maison.home_assistant.house_tools import _home_snapshot

    return _home_snapshot()


def _plex() -> list[dict[str, Any]]:
    base, jeton = os.environ.get("JARVIS_PLEX_URL", "").rstrip("/"), os.environ.get("JARVIS_PLEX_TOKEN", "")
    if not base:
        return []
    req = request.Request(f"{base}/status/sessions", headers={"X-Plex-Token": jeton, "Accept": "application/json"})
    with request.urlopen(req, timeout=6) as r:
        meta = (json.loads(r.read()).get("MediaContainer") or {}).get("Metadata") or []
    res = []
    for m in meta:
        titre = m.get("title") or ""
        if m.get("type") == "episode":
            titre = f"{m.get('grandparentTitle', '')} · S{m.get('parentIndex', '?')}E{m.get('index', '?')} · {titre}"
        duree, pos = int(m.get("duration") or 0), int(m.get("viewOffset") or 0)
        res.append({"titre": titre, "lecteur": (m.get("Player") or {}).get("title", ""),
                    "etat": (m.get("Player") or {}).get("state", ""), "qui": (m.get("User") or {}).get("title", ""),
                    "progression": round(100 * pos / duree) if duree else None,
                    "affiche": str(m.get("ratingKey") or "")})
    return res


def _pi() -> dict[str, Any]:
    from jarvis_core.modules.satellites.satellite_salon import satellite

    r = satellite.resume(satellite.lire(journal=0))
    return {k: r.get(k) for k in ("en_ligne", "version", "mode", "micro", "enceintes", "camera", "latence_core_ms",
                                  "remarque") if k in r}


def _prodesk() -> dict[str, Any]:
    from jarvis_core.brain import sante

    services = {}
    for nom in [s for s in sante.SERVICES_UTILISATEUR.split(",")] + ["jarvis-core"]:
        services[nom] = sante.service_actif(nom, utilisateur=True)
    for nom in sante.SERVICES_SYSTEME.split(","):
        services[nom] = sante.service_actif(nom, utilisateur=False)
    t, m = sante.temperature(), sante.memoire_disponible_pct()
    return {"temperature": round(t) if t is not None else None, "memoire_libre": round(m) if m is not None else None,
            "disques": {k: round(v) for k, v in sante.disques().items()},
            "services": {k: v for k, v in services.items() if v is not None}}


def _en_ligne(url: str) -> bool:
    try:
        with request.urlopen(request.Request(url, headers={"User-Agent": "Jarvis"}), timeout=5) as r:
            return r.status < 500
    except Exception as exc:  # noqa: BLE001
        return getattr(exc, "code", 999) < 500


def _vps() -> dict[str, Any]:
    return {"ntfy": _en_ligne(VPS_SANTE[0]), "headscale": _en_ligne(VPS_SANTE[1])}


def _sites() -> list[dict[str, Any]]:
    from jarvis_core.modules.dev.production.deployed_tools import deployed

    res = []
    for projet, liste in deployed().items():
        for s in liste[:4]:
            if s.get("url"):
                res.append({"projet": projet, "nom": s.get("name") or projet, "en_ligne": _en_ligne(s["url"])})
    return res[:12]


def _ipads() -> dict[str, int]:
    from jarvis_core.brain import tablettes

    return tablettes.minutes()


def _projets() -> list[dict[str, Any]]:
    from jarvis_core.modules.satellites.satellite_salon.salon_gateway import etat_projets

    return [{"projet": p["projet"], "integres": p["lots_integres"], "total": p["lots_total"],
             "agents": p.get("agents_au_travail") or 0} for p in etat_projets()]


def _volets() -> dict[str, list[dict[str, Any]]]:
    """Les évènements du jour, rangés par volet comme les notifications (ntfy_tools.VOLET_DE_SOURCE)."""
    from datetime import datetime

    from jarvis_core.brain.evenements import historique
    from jarvis_core.modules.communication.messages.ntfy_tools import VOLET_DE_SOURCE

    minuit = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    out: dict[str, list[dict[str, Any]]] = {"alertes": [], "famille": [], "maison": [], "projets": []}
    for e in historique(100, depuis_s=max(1.0, time.time() - minuit)):
        v = VOLET_DE_SOURCE.get(e.source)
        if v is None and e.priorite >= 4:
            v = "alertes"
        if v in out and e.priorite >= 2 and len(out[v]) < 6:
            out[v].append({"heure": time.strftime("%H:%M", time.localtime(e.quand)), "texte": e.texte,
                           "alerte": e.priorite >= 4})
    return out


async def etat() -> dict[str, Any]:
    from jarvis_core.socle.securite.privacy import camera_masked, scrub_data

    pi, cams, maison, plex, prodesk, vps, sites, ipads, projets, volets = await asyncio.gather(
        _borne("pi", _pi), _borne("caméras", _cameras_ha), _borne("home assistant", _maison_ha),
        _borne("plex", _plex), _borne("prodesk", _prodesk), _borne("vps", _vps), _borne("sites", _sites, 20.0),
        _borne("ipads", _ipads), _borne("projets", _projets), _borne("volets", _volets))
    cameras: list[dict[str, Any]] = []
    if not camera_masked():
        if isinstance(pi, dict) and pi.get("en_ligne"):
            cameras.append({"id": "pi-salon", "nom": "Salon (Pi)"})
        if isinstance(cams, list):
            cameras += [{"id": c["id"], "nom": c["nom"]} for c in cams]
    vue = {
        "heure": time.strftime("%H:%M:%S"),
        "cameras": cameras, "cameras_masquees": camera_masked(),
        "plex": plex, "maison": maison, "pi": pi, "prodesk": prodesk, "vps": vps, "sites": sites,
        "ipads": ipads, "ipad_limite": _limite_ipad(), "projets": projets, "volets": volets,
    }
    return scrub_data(vue)


def _limite_ipad() -> int:
    try:
        from jarvis_core.brain.tablettes import seuil_min

        return seuil_min()
    except Exception:  # noqa: BLE001
        return 300


def _image_ha(entite: str) -> bytes | None:
    ha = _ha()
    if entite not in {c["id"] for c in _cameras_ha()}:
        return None
    req = request.Request(f"{ha.url.rstrip('/')}/api/camera_proxy/{entite}",
                          headers={"Authorization": f"Bearer {ha.token}"})
    with request.urlopen(req, timeout=8) as r:
        return r.read()


async def camera(ident: str) -> bytes | None:
    from jarvis_core.socle.securite.privacy import camera_masked

    if camera_masked():
        return None
    if ident == "pi-salon":
        from jarvis_core.modules.satellites.satellite_salon import satellite

        return await _borne("caméra du Pi", satellite.instantane)
    if _CAMERA_HA.match(ident):
        img = await _borne("caméra HA", lambda: _image_ha(ident))
        return img if isinstance(img, bytes) else None
    return None


async def affiche(cle: str) -> bytes | None:
    if not cle.isdigit() or len(cle) > 12:
        return None
    from jarvis_core.surfaces.uiproxy import _poster

    img = await _borne("affiche", lambda: _poster(cle))
    return img if isinstance(img, bytes) else None


Image = Callable[[str], Awaitable[bytes | None]]
__all__ = ["affiche", "camera", "etat"]
