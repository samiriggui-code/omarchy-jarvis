"""Ce que Home Assistant DÉCLARE (module Home Assistant) : ses appareils, ses entités, la technologie qui contrôle
chacune (l'intégration), ce qui est un réglage ou un diagnostic, et les appareils qu'il a découverts sans qu'ils
soient encore raccordés. Home Assistant détecte et rend pilotable ; Jarvis lit ce registre, il ne le recopie pas.

  await lire() → {"appareils": {id: {...}}, "entites": {entity_id: {...}}, "zones": {...}, "integrations": {...},
                  "decouverts": [...], "liens": {...}}   (gardé 60 s)

Par l'API WebSocket de Home Assistant (config/device_registry/list, config/entity_registry/list, area et floor,
config_entries/get, config_entries/flow/progress) : lecture seule. `liens` vient des paquets de Jarvis (dépôt et
~/.config/jarvis/homeassistant/packages) : ce qui relie une entité SANS appareil à sa machine (IP d'un capteur de
présence, entité suivie par un history_stats, préfixe des capteurs de l'iLO).
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.homeassistant.registre")
_CACHE: dict[str, Any] = {"quand": -1e9, "donnees": None}
FRAICHEUR = 60.0

# La technologie d'une intégration, dite simplement (domaine Home Assistant → libellé). Inconnue : le domaine.
TECHNOLOGIES = {
    "apple_tv": "Apple TV (protocole Companion / AirPlay)", "androidtv": "Android TV par ADB", "androidtv_remote": "Android TV Remote",
    "cast": "Google Cast", "smartthings": "SmartThings (nuage Samsung)", "freebox": "API Freebox OS", "upnp": "UPnP / IGD",
    "ipp": "IPP (impression réseau)", "plex": "Plex Media Server", "command_line": "Commande de Jarvis (ping)",
    "history_stats": "Statistiques d'historique", "hp_ilo": "HP iLO", "template": "Modèle Home Assistant", "dlna_dms": "DLNA",
    "dlna_dmr": "DLNA (lecteur)", "braviatv": "Sony Bravia (IP Control)", "samsungtv": "Samsung TV (Tizen)", "hue": "Philips Hue",
    "zha": "Zigbee (ZHA)", "mqtt": "MQTT", "esphome": "ESPHome", "shelly": "Shelly", "tplink": "TP-Link Kasa / Tapo",
    "sonos": "Sonos", "mobile_app": "Application Home Assistant", "bluetooth": "Bluetooth", "matter": "Matter",
    "homekit_controller": "HomeKit", "tuya": "Tuya", "netatmo": "Netatmo", "met": "Météo", "sun": "Soleil",
}


def technologie(domaine: str) -> str:
    return TECHNOLOGIES.get(domaine, domaine)


async def _ws(ha: Any, types: list[str]) -> dict[str, Any]:
    import aiohttp

    url = ha.url.replace("http", "ws", 1) + "/api/websocket"
    sortie: dict[str, Any] = {}
    async with aiohttp.ClientSession() as s, s.ws_connect(url, timeout=aiohttp.ClientWSTimeout(ws_close=5), max_msg_size=0) as ws:
        await ws.receive_json(timeout=5)
        await ws.send_json({"type": "auth", "access_token": ha.token})
        if (await ws.receive_json(timeout=5)).get("type") != "auth_ok":
            raise PermissionError("Home Assistant refuse le jeton")
        for i, t in enumerate(types, 1):
            await ws.send_json({"id": i, "type": t})
        while len(sortie) < len(types):
            r = await ws.receive_json(timeout=10)
            if r.get("type") == "result":
                sortie[types[int(r["id"]) - 1]] = r.get("result") if r.get("success") else None
    return sortie


async def lire(ha: Any | None = None) -> dict[str, Any] | None:
    """Le registre de Home Assistant (gardé 60 s). None s'il ne répond pas et qu'on n'a rien en mémoire."""
    if time.monotonic() - _CACHE["quand"] < FRAICHEUR and _CACHE["donnees"] is not None:
        return _CACHE["donnees"]
    if ha is None:
        from jarvis_core.modules.maison.home_assistant.homeassistant import HomeAssistantAdapter

        ha = HomeAssistantAdapter()
    try:
        r = await _ws(ha, ["config/device_registry/list", "config/entity_registry/list", "config/area_registry/list",
                           "config/floor_registry/list", "config_entries/get", "config_entries/flow/progress"])
    except Exception as exc:  # noqa: BLE001
        logger.warning("registre de Home Assistant illisible : %s", exc)
        return _CACHE["donnees"]
    etages = {f["floor_id"]: f.get("name", "") for f in r.get("config/floor_registry/list") or []}
    zones = {z["area_id"]: {"nom": z.get("name", ""), "etage": etages.get(z.get("floor_id") or "", "")}
             for z in r.get("config/area_registry/list") or []}
    integrations = {e["entry_id"]: {"domaine": e.get("domain", ""), "titre": e.get("title", ""), "etat": e.get("state", "")}
                    for e in r.get("config_entries/get") or []}
    appareils = {}
    for d in r.get("config/device_registry/list") or []:
        if d.get("disabled_by"):
            continue
        appareils[d["id"]] = {
            "id": d["id"], "nom": d.get("name_by_user") or d.get("name") or "", "modele": d.get("model") or "",
            "modele_id": d.get("model_id") or "", "fabricant": d.get("manufacturer") or "", "zone": d.get("area_id") or "",
            "logiciel": d.get("sw_version") or "", "materiel": d.get("hw_version") or "", "service": d.get("entry_type") == "service",
            "macs": sorted({str(v).upper() for k, v in d.get("connections") or [] if k == "mac"}),
            "integrations": sorted({integrations.get(e, {}).get("domaine", "") for e in d.get("config_entries") or []} - {""}),
            "etat_integrations": sorted({integrations.get(e, {}).get("etat", "") for e in d.get("config_entries") or []} - {""}),
            "lien": d.get("configuration_url") or ""}
    entites = {e["entity_id"]: {"appareil": e.get("device_id") or "", "integration": e.get("platform") or "",
                                "categorie": e.get("entity_category") or "", "zone": e.get("area_id") or "",
                                "cache": bool(e.get("hidden_by")), "coupe": bool(e.get("disabled_by"))}
               for e in r.get("config/entity_registry/list") or []}
    decouverts = [{"integration": f.get("handler", ""), "technologie": technologie(f.get("handler", "")),
                   "nom": ((f.get("context") or {}).get("title_placeholders") or {}).get("name", ""),
                   "source": (f.get("context") or {}).get("source", "")}
                  for f in r.get("config_entries/flow/progress") or [] if (f.get("context") or {}).get("source") not in ("user", None)]
    donnees = {"appareils": appareils, "entites": entites, "zones": zones, "integrations": integrations,
               "decouverts": decouverts, "liens": liens_paquets()}
    _CACHE.update(quand=time.monotonic(), donnees=donnees)
    return donnees


def _plier(t: str) -> str:
    from jarvis_core.socle.util.texte import cle_alnum

    return cle_alnum(str(t))


def _paquets() -> list[Path]:
    """Les paquets Home Assistant de Jarvis : ceux du dépôt et la vraie carte du foyer (hors dépôt)."""
    racine = Path(__file__).resolve().parents[5] / "omarchy" / "homeassistant" / "packages"
    return sorted(racine.glob("*.yaml")) + sorted((Path.home() / ".config/jarvis/homeassistant/packages").glob("*.yaml"))


def liens_paquets() -> dict[str, Any]:
    """Ce que les paquets de Jarvis disent des entités SANS appareil dans Home Assistant — des liens exacts, pas des
    ressemblances de noms : {"ip": {nom plié: IP} (présence par ping), "suit": {nom plié: entité suivie}
    (history_stats : « Temps d'écran iPad 1 » suit binary_sensor.ipad_1), "ilo": [préfixes d'entités de l'iLO],
    "paquet": {nom plié: paquet qui la définit} (« Écran salon » → jarvis_ecran_salon : une preuve pour sa fiche)}."""
    import yaml

    class _Chargeur(yaml.SafeLoader):
        pass

    _Chargeur.add_multi_constructor("!", lambda ch, suffixe, noeud: None)   # !secret… : la valeur ne nous sert pas
    liens: dict[str, Any] = {"ip": {}, "suit": {}, "ilo": [], "paquet": {}}
    for f in _paquets():
        try:
            d = yaml.load(f.read_text(encoding="utf-8"), Loader=_Chargeur) or {}   # noqa: S506 — SafeLoader
        except (OSError, yaml.YAMLError):
            continue
        # la vraie carte du foyer (hors dépôt) décrit le RÉSEAU, pas un appareil : ses noms ne désignent pas un paquet
        carte_reseau = f.name.startswith("jarvis_reseau")
        for e in d.get("command_line") or []:
            for b in (e or {}).values():
                if not (isinstance(b, dict) and b.get("name")):
                    continue
                if not carte_reseau:
                    liens["paquet"][_plier(str(b["name"]))] = f.stem
                # l'adresse sondée, par ping ou par un port (nc -z …) : celle de la machine
                if m := re.search(r"(?:ping|nc)\b[^\n]*?(\d+\.\d+\.\d+\.\d+)", str(b.get("command") or "")):
                    liens["ip"][_plier(str(b["name"]))] = m.group(1)
        for s in d.get("sensor") or []:
            if not isinstance(s, dict):
                continue
            if s.get("platform") == "history_stats" and s.get("name") and s.get("entity_id"):
                liens["suit"][_plier(str(s["name"]))] = str(s["entity_id"])
            if s.get("platform") == "hp_ilo":
                liens["ilo"].append("sensor." + re.sub(r"\W+", "_", str(s.get("name") or "HP ILO").lower()).strip("_") + "_")
                liens["paquet"]["ilo:" + liens["ilo"][-1]] = f.stem
    return liens


def ip_ilo() -> str:
    import os
    import socket
    from urllib.parse import urlparse

    hote = urlparse(os.environ.get("JARVIS_ILO_URL", "")).hostname or ""
    try:
        return socket.gethostbyname(hote) if hote else ""
    except OSError:
        return ""

