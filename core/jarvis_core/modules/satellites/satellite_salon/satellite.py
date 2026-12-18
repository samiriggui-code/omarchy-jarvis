"""Le satellite du salon vu par le Core : état RÉEL lu sur le Raspberry Pi, jamais simulé.

Le satellite (`~/Projects/satellite-salon`, contrat `.agents/coordination/CONTRAT.md`) répond sur trois ports :

  :8770  API d'état  GET /api/health (public) ; /api/etat, /api/clients, /api/appels, /api/evenements,
                     /api/camera/instantane.jpg (jeton admin `JARVIS_SATELLITE_ADMIN_TOKEN`)
  :8767  oreille     GET /health (public) — c'est aussi tout ce que dit l'ancien `jarvis-ear`
  :8768  caméra      GET /health, /snapshot.jpg, /stream.mjpg

Adresse jamais écrite en dur, dans cet ordre :
  1. `JARVIS_SATELLITE_URL` (si samir l'a fixée) ;
  2. l'adresse d'où le satellite s'est annoncé au Core (`/v1/devices/*` reçus par salon_ingest) ;
  3. la configuration salon déjà en place (`JARVIS_SALON_SPEAKER_URL`, `JARVIS_SALON_CAM_HOST`, `JARVIS_SALON_CAM_URL`) ;
  4. le nom d'hôte annoncé dans le registre des appareils (`<hôte>.local`).

`lire()` rend une vue SANS adresse, sans URL ni jeton : c'est elle qui part à l'interface et au cerveau. Injoignable →
`en_ligne` faux et la raison ; aucune valeur n'est inventée (une information absente reste `None`).
"""
from __future__ import annotations

import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib import error, parse, request

DEVICE_ID = "pi-salon"
TIMEOUT_S = 2.5
PORT_API, PORT_OREILLE, PORT_CAMERA = 8770, 8767, 8768

# Adresse d'où le satellite s'est annoncé (device_id → (hôte, instant)), tenue par salon_ingest.
_annonces: dict[str, tuple[str, float]] = {}

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d{2,5})?\b")
_HOTE_PORT = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:local|lan|home|box)(?::\d{2,5})?\b", re.I)


def noter_annonce(device_id: str, hote: str) -> None:
    """Appelé par salon_ingest à chaque annonce ou battement accepté du satellite."""
    if device_id and hote and not hote.startswith("127."):
        _annonces[device_id] = (hote, time.time())


def _hote_de(url: str) -> tuple[str, int | None]:
    p = parse.urlsplit(url if "://" in url else f"http://{url}")
    return p.hostname or "", p.port


def _registre() -> Any:
    try:
        from jarvis_core.modules.satellites.satellite_salon.salon_ingest import _Handler

        return _Handler.devices
    except Exception:  # noqa: BLE001 — Core pas monté (tests) : pas de registre
        return None


def adresses() -> dict[str, Any] | None:
    """Bases HTTP des trois ports et d'où vient l'adresse. None : aucune source ne donne le satellite."""
    env = os.environ.get
    ports = {"api": PORT_API, "oreille": PORT_OREILLE, "camera": PORT_CAMERA}
    for cle, var in (("api", "JARVIS_SATELLITE_URL"), ("oreille", "JARVIS_SALON_SPEAKER_URL"), ("camera", "JARVIS_SALON_CAM_URL")):
        port = _hote_de((env(var) or "").strip())[1]
        if port:
            ports[cle] = port

    hote, source = "", ""
    if (env("JARVIS_SATELLITE_URL") or "").strip():
        hote, source = _hote_de(env("JARVIS_SATELLITE_URL", "").strip())[0], "config"
    if not hote and DEVICE_ID in _annonces:
        hote, source = _annonces[DEVICE_ID][0], "annonce"
    if not hote:
        for var in ("JARVIS_SALON_SPEAKER_URL", "JARVIS_SALON_CAM_HOST", "JARVIS_SALON_CAM_URL"):
            v = (env(var) or "").strip()
            if v and (hote := _hote_de(v)[0]):
                source = "config_salon"
                break
    if not hote:
        reg = _registre()
        dev = reg.get_device(DEVICE_ID) if reg is not None else None
        nom = str((dev.metadata if dev else {}).get("host") or "").strip()
        if nom:
            hote, source = (nom if "." in nom else f"{nom}.local"), "registre"
    if not hote:
        return None
    return {"source": source, **{k: f"http://{hote}:{p}" for k, p in ports.items()}}


def _admin() -> str:
    return (os.environ.get("JARVIS_SATELLITE_ADMIN_TOKEN") or "").strip()


def _get(url: str, jeton: str = "", *, binaire: bool = False) -> tuple[int, Any]:
    """(code HTTP, corps). 0 = injoignable (connexion refusée, délai, nom inconnu)."""
    h = {"Accept": "image/jpeg" if binaire else "application/json"}
    if jeton:
        h["Authorization"] = f"Bearer {jeton}"
    try:
        with request.urlopen(request.Request(url, headers=h), timeout=TIMEOUT_S) as r:
            raw = r.read()
            return r.status, raw if binaire else json.loads(raw.decode("utf-8"))
    except error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            return exc.code, None
    except (error.URLError, OSError, ValueError):
        return 0, None


def _propre(texte: Any) -> str:
    """Un message du satellite, sans URL ni adresse (il peut citer celle du Core)."""
    s = _URL.sub("(adresse)", str(texte or ""))
    s = _IP.sub("(adresse)", s)
    return _HOTE_PORT.sub("(adresse)", s)[:200]


def _garder(d: Any, cles: tuple[str, ...]) -> dict[str, Any] | None:
    return {k: d.get(k) for k in cles} if isinstance(d, dict) else None


def _liste(corps: Any, cle: str) -> list[dict[str, Any]]:
    v = corps.get(cle) if isinstance(corps, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _depuis_api(etat: dict[str, Any]) -> dict[str, Any]:
    core = _garder(etat.get("core"), ("etat", "source", "dernier_contact", "latence_ms", "derniere_erreur"))
    if core is not None:
        core["derniere_erreur"] = _propre(core["derniere_erreur"]) if core["derniere_erreur"] else None
    sat = etat.get("satellite") or {}
    return {
        "version": sat.get("version"), "mode": sat.get("mode"), "uptime_s": sat.get("uptime_s"),
        "core": core,
        "annonce": _garder(etat.get("annonce"), ("enregistre", "dernier_battement", "intervalle_s")),
        "micro": _garder(etat.get("micro"), ("etat", "muet", "mot_de_reveil", "reveil_actif", "dernier_reveil", "derniere_phrase")),
        "enceintes": _garder(etat.get("enceintes"), ("etat", "derniere_lecture")),
        "camera": _garder(etat.get("camera"), ("etat", "spectateurs")),
        "freebox": _garder(etat.get("freebox"), ("etat",)),
        "passerelle": _garder(etat.get("passerelle"), ("etat", "jetons_actifs", "clients_actifs_5min", "appels_total")),
    }


def _depuis_oreille(h: dict[str, Any]) -> dict[str, Any]:
    """Ancien `jarvis-ear` (ou oreille du nouveau satellite) : ce que dit son /health, rien de plus."""
    return {
        "micro": {"etat": "ecoute" if h.get("listen") else ("absent" if not h.get("mic") else "arrete"), "muet": None,
                  "mot_de_reveil": h.get("wake_model"), "reveil_actif": bool(h.get("wake")),
                  "dernier_reveil": None, "derniere_phrase": None},
        "enceintes": {"etat": "pret" if h.get("device") else "absent", "derniere_lecture": None},
        "core_configure": bool(h.get("core")),
    }


def _registre_vue() -> dict[str, Any] | None:
    reg = _registre()
    dev = reg.get_device(DEVICE_ID) if reg is not None else None
    if dev is None:
        return None
    return {"en_ligne": bool(dev.online), "vu_il_y_a_s": max(0, int(time.time() - dev.last_seen)),
            "logiciel": dev.runtime_kind or None, "capacites": sorted(dev.capabilities)}


def lire(*, journal: int = 12) -> dict[str, Any]:
    """État complet, lu à l'instant sur le satellite. Ne lève jamais."""
    t0 = time.time()
    vue: dict[str, Any] = {
        "en_ligne": False, "verifie_le": t0, "logiciel": None, "source_adresse": None, "api": "injoignable", "raison": "",
        "version": None, "mode": None, "uptime_s": None, "core": None, "annonce": None, "micro": None, "enceintes": None,
        "camera": None, "freebox": None, "passerelle": None, "sessions": [], "appels": [], "evenements": [],
        "registre": _registre_vue(), "core_configure": None,
    }
    base = adresses()
    if base is None:
        vue["raison"] = "aucune adresse : le satellite ne s'est pas annoncé et rien n'est configuré"
        return vue
    vue["source_adresse"] = base["source"]

    with ThreadPoolExecutor(max_workers=3) as ex:
        f_api = ex.submit(_get, base["api"] + "/api/health")
        f_or = ex.submit(_get, base["oreille"] + "/health")
        f_cam = ex.submit(_get, base["camera"] + "/health")
        (c_api, api), (c_or, oreille), (c_cam, cam) = f_api.result(), f_or.result(), f_cam.result()

    if c_or == 200 and isinstance(oreille, dict):
        vue.update(_depuis_oreille(oreille))
        vue["logiciel"] = "jarvis-ear" if oreille.get("role") == "salon-ear" else oreille.get("role")
    vue["camera"] = {"etat": "pret" if c_cam == 200 else ("absent" if c_cam == 503 else "injoignable"), "spectateurs": None}

    if c_api == 200 and isinstance(api, dict) and api.get("role") == "satellite":
        vue["logiciel"], vue["version"] = "satellite", api.get("version")
        jeton = _admin()
        if not jeton:
            vue["api"] = "sans_jeton"
        else:
            lim = max(1, min(journal, 50))
            with ThreadPoolExecutor(max_workers=4) as ex:
                fs = {k: ex.submit(_get, base["api"] + chemin, jeton) for k, chemin in (
                    ("etat", "/api/etat"), ("clients", "/api/clients"),
                    ("appels", f"/api/appels?limite={lim}"), ("evenements", f"/api/evenements?limite={lim}"))}
                r = {k: f.result() for k, f in fs.items()}
            code, etat = r["etat"]
            if code in (401, 403):
                vue["api"] = "refusee"
            elif code == 429:
                vue["api"] = "limitee"
            elif code == 200 and isinstance(etat, dict):
                vue["api"] = "ok"
                cam_api = (etat.get("camera") or {}).get("etat")
                vue.update(_depuis_api(etat))
                if vue["camera"] is not None and c_cam != 200 and cam_api == "pret":
                    vue["camera"]["etat"] = "pret"
                c, d = r["clients"]
                if c == 200:
                    vue["sessions"] = [_garder(x, ("nom", "type", "branche", "revoque", "dernier_usage", "appels_total",
                                                    "dernier_outil")) for x in _liste(d, "clients")]
                c, d = r["appels"]
                if c == 200:
                    vue["appels"] = [{**_garder(x, ("ts", "client_nom", "outil", "statut", "duree_ms")),
                                      "resume": _propre(x.get("resume"))} for x in _liste(d, "appels")][:lim]
                c, d = r["evenements"]
                if c == 200:
                    vue["evenements"] = [{**_garder(x, ("ts", "type", "niveau")), "message": _propre(x.get("message"))}
                                         for x in _liste(d, "evenements")][:lim]
            else:
                vue["api"] = "erreur"
    elif c_api == 0:
        vue["api"] = "absente" if c_or == 200 else "injoignable"
    else:
        vue["api"] = "erreur"

    vue["en_ligne"] = 200 in (c_api, c_or, c_cam)
    if not vue["en_ligne"]:
        vue["raison"] = "le satellite ne répond sur aucun de ses ports (éteint, débranché ou hors du réseau)"
    elif vue["api"] == "absente":
        vue["raison"] = "l'ancien service jarvis-ear répond, mais le nouveau satellite (page d'état) n'est pas installé"
    elif vue["api"] == "sans_jeton":
        vue["raison"] = "jeton d'administration du satellite absent côté Core : détail des sessions et du journal indisponible"
    elif vue["api"] == "refusee":
        vue["raison"] = "le satellite refuse le jeton d'administration du Core"
    vue["duree_ms"] = int((time.time() - t0) * 1000)
    return vue


def instantane() -> bytes | None:
    """Une image JPEG de la caméra du salon, lue à l'instant (aperçu en direct de la fenêtre). None : pas d'image."""
    base = adresses()
    if base is None:
        return None
    jeton_salon = (os.environ.get("JARVIS_SALON_TOKEN") or "").strip()
    code, img = _get(base["camera"] + "/snapshot.jpg", jeton_salon, binaire=True)
    if code == 200 and img:
        return img
    if _admin():
        code, img = _get(base["api"] + "/api/camera/instantane.jpg", _admin(), binaire=True)
        if code == 200 and img:
            return img
    return None


def resume(vue: dict[str, Any]) -> dict[str, Any]:
    """Ce que le cerveau reçoit : l'essentiel, en clair, sans adresse (il le dit à voix haute)."""
    if not vue["en_ligne"]:
        return {"en_ligne": False, "raison": vue["raison"], "annonce_au_core": vue["registre"]}
    micro, enc, cam = vue["micro"] or {}, vue["enceintes"] or {}, vue["camera"] or {}
    out: dict[str, Any] = {
        "en_ligne": True, "logiciel": vue["logiciel"], "version": vue["version"], "mode": vue["mode"],
        "core_vu_par_le_pi": (vue["core"] or {}).get("etat") if vue["core"] else
        ("configuré (l'ancien service ne dit pas s'il est joint)" if vue["core_configure"] else None),
        "latence_core_ms": (vue["core"] or {}).get("latence_ms"),
        "micro": micro.get("etat"), "mot_de_reveil": micro.get("mot_de_reveil") if micro.get("reveil_actif") else None,
        "enceintes": enc.get("etat"), "camera": cam.get("etat"),
        "sessions_branchees": [s["nom"] for s in vue["sessions"] if s.get("branche")],
        "derniers_appels": [f"{a['client_nom'] or '?'} · {a['outil']} · {a['statut']}" for a in vue["appels"][:5]],
        "annonce_au_core": vue["registre"],
    }
    if vue["raison"]:
        out["remarque"] = vue["raison"]
    return out
