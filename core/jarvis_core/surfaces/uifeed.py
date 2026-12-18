"""Données de l'interface plein écran : système (2 s) et maison (30 s).

N'émet que si une interface écoute le pont WebSocket (rien à calculer sinon).
  {t:"sys", cpu, cores[], mem, mem_total, temp, rx, tx, disk, load, uptime, top}
  {t:"env", plex, ha, server:{power,temp}, devices, planes, model, voice:{configured,used,limit,reset,status,tier|error}, claude:{used,budget,pct}}
"""
from __future__ import annotations

import asyncio
import datetime
import glob
import json
import logging
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib import request

import psutil

if TYPE_CHECKING:
    from .bridge import OrbBridge

logger = logging.getLogger("jarvis.uifeed")
_KNOWN = Path.home() / ".local/state/jarvis/known_devices.json"


def _temp() -> float | None:
    try:
        t = psutil.sensors_temperatures()
    except Exception:  # noqa: BLE001
        return None
    for key in ("coretemp", "k10temp", "zenpower", "acpitz"):
        if t.get(key):
            return max(s.current for s in t[key])
    return None


def _top() -> dict[str, Any] | None:
    best = None
    for p in psutil.process_iter(["name", "cpu_percent"]):
        c = p.info.get("cpu_percent") or 0.0
        if best is None or c > best[1]:
            best = (p.info.get("name") or "?", c)
    return {"name": best[0], "cpu": best[1]} if best else None


def _ok(url: str, headers: dict[str, str] | None = None) -> bool:
    try:
        with request.urlopen(request.Request(url, headers=headers or {}), timeout=4) as r:
            return r.status < 400
    except Exception:  # noqa: BLE001
        return False


async def _planes() -> int | None:
    proc = await asyncio.create_subprocess_exec(
        "qs", "-p", "/usr/share/omarchy/shell", "ipc", "call", "flightline", "status",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    out, _ = await proc.communicate()
    try:
        return int(json.loads(out).get("overhead"))
    except Exception:  # noqa: BLE001
        return None


async def _server() -> dict[str, Any] | None:
    try:
        from jarvis_core.modules.maison.cinema.server_tools import _redfish

        sysd = await _redfish("GET", "/redfish/v1/Systems/1/")
        th = await _redfish("GET", "/redfish/v1/Chassis/1/Thermal/")
        cpu = next((t.get("ReadingCelsius", t.get("CurrentReading")) for t in th.get("Temperatures", [])
                    if "CPU" in str(t.get("Name"))), None)
        return {"power": sysd.get("PowerState"), "temp": cpu}
    except Exception:  # noqa: BLE001
        return None


_voice_cache: tuple[float, dict[str, Any] | None] = (0.0, None)
VOIX_RELECTURE_S = 600.0        # crédit ElevenLabs relu toutes les 10 min…
VOIX_APRES_SYNTHESE_S = 30.0    # …et après chaque synthèse, au plus une fois par poussée « env » (30 s)


def _voice() -> dict[str, Any]:
    """Crédit ElevenLabs lu par `GET /v1/user/subscription` : caractères utilisés / limite, remise à zéro, statut.

    Jamais de faux chiffre : sans clé, `{"configured": False}` (« non configuré » dans le HUD) ; API en échec,
    `{"configured": True, "error": …}` sans nombres. Relu toutes les 10 min, et après chaque synthèse
    (`voice.elevenlabs.DERNIERE_SYNTHESE`, posée par l'appel entier comme par la voix en flux).
    """
    global _voice_cache
    from ..connexions.elevenlabs import client as elevenlabs

    age = time.monotonic() - _voice_cache[0]
    apres_synthese = elevenlabs.DERNIERE_SYNTHESE > _voice_cache[0] and age >= VOIX_APRES_SYNTHESE_S
    if _voice_cache[1] is not None and age < VOIX_RELECTURE_S and not apres_synthese:
        return _voice_cache[1]
    from ..usage import fetch_elevenlabs_subscription

    sub = fetch_elevenlabs_subscription()
    if sub.get("ok"):
        val: dict[str, Any] = {"configured": True, "used": sub.get("character_count"), "limit": sub.get("character_limit"),
                               "reset": sub.get("next_character_count_reset_unix"), "status": sub.get("status"),
                               "tier": sub.get("tier")}
    elif sub.get("configured"):
        logger.debug("uifeed ElevenLabs : %s", sub.get("error"))
        val = {"configured": True, "error": str(sub.get("error") or "indisponible")[:120]}
    else:
        val = {"configured": False}
    _voice_cache = (time.monotonic(), val)
    return val


def credit_api() -> dict[str, Any] | None:
    from ..usage import credit_api as lire

    return lire()


_claude_cache: tuple[float, dict[str, Any] | None] = (0.0, None)


def _claude() -> dict[str, Any] | None:
    """Tokens Claude Code consommés aujourd'hui (logs ~/.claude, rafraîchi chaque minute).

    Budget journalier : JARVIS_CLAUDE_DAILY_BUDGET (défaut 20 M, entrée + sortie, cache lu exclu).
    """
    global _claude_cache
    if time.monotonic() - _claude_cache[0] < 60:
        return _claude_cache[1]
    start = datetime.datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    root = str(Path.home() / ".claude/projects")
    seen: set[tuple[Any, Any]] = set()
    used = 0
    for f in glob.glob(f"{root}/*/*.jsonl") + glob.glob(f"{root}/*/*/subagents/*.jsonl"):
        try:
            if datetime.datetime.fromtimestamp(os.path.getmtime(f)).astimezone() < start:
                continue
            with open(f, errors="ignore") as fh:
                for line in fh:
                    if '"usage"' not in line:
                        continue
                    e = json.loads(line)
                    m = e.get("message") or {}
                    u = m.get("usage")
                    if not u or e.get("type") != "assistant":
                        continue
                    if datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")) < start:
                        continue
                    k = (m.get("id"), e.get("requestId"))
                    if k in seen:
                        continue
                    seen.add(k)
                    used += (u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                             + u.get("output_tokens", 0))
        except Exception:  # noqa: BLE001
            continue
    budget = int(os.environ.get("JARVIS_CLAUDE_DAILY_BUDGET") or 20_000_000)
    val = {"used": used, "budget": budget, "pct": round(100 * used / budget)}
    _claude_cache = (time.monotonic(), val)
    return val


async def run(bridge: "OrbBridge") -> None:
    psutil.cpu_percent(percpu=True)
    for p in psutil.process_iter(["cpu_percent"]):
        pass  # amorce les compteurs
    net0, t0 = psutil.net_io_counters(), time.monotonic()
    last_env = 0.0
    while True:
        await asyncio.sleep(2)
        if not bridge.has_ui():
            net0, t0 = psutil.net_io_counters(), time.monotonic()
            continue
        try:
            net, t = psutil.net_io_counters(), time.monotonic()
            dt = max(0.5, t - t0)
            vm = psutil.virtual_memory()
            cores = psutil.cpu_percent(percpu=True)
            bridge.emit({
                "t": "sys",
                "cpu": sum(cores) / max(1, len(cores)), "cores": cores,
                "mem": vm.used, "mem_total": vm.total, "temp": _temp(),
                # jamais négatif : les compteurs additionnent toutes les interfaces, et le total baisse quand l'une
                # disparaît (veth docker…) ; l'interface en tirait log10(négatif) = NaN pour la jauge réseau
                "rx": max(0.0, (net.bytes_recv - net0.bytes_recv) / dt), "tx": max(0.0, (net.bytes_sent - net0.bytes_sent) / dt),
                "disk": psutil.disk_usage(str(Path.home())).percent,
                "load": os.getloadavg()[0], "uptime": time.time() - psutil.boot_time(),
                "top": await asyncio.to_thread(_top),
            })
            net0, t0 = net, t
            if t - last_env > 30:
                last_env = t
                hass_url = os.environ.get("JARVIS_HASS_URL", "http://127.0.0.1:8123").rstrip("/")
                tok = os.environ.get("JARVIS_HASS_TOKEN", "")
                plex = os.environ.get("JARVIS_PLEX_URL", "").rstrip("/")
                try:
                    devices = len(json.loads(_KNOWN.read_text()))
                except Exception:  # noqa: BLE001
                    devices = 0
                from jarvis_core.socle.moteur.moteur import cerveau_actif
                _c = cerveau_actif()
                bridge.emit({
                    "t": "env",
                    "plex": await asyncio.to_thread(_ok, plex + "/identity"),
                    "ha": await asyncio.to_thread(_ok, hass_url + "/api/", {"Authorization": f"Bearer {tok}"}),
                    "server": await _server(),
                    "devices": devices,
                    "planes": await _planes(),
                    "model": _c["modele"],
                    "moteur": _c["nom"],
                    "cerveau": _c["libelle"],
                    "voice": await asyncio.to_thread(_voice),
                    "claude": await asyncio.to_thread(_claude),
                    "credit_api": await asyncio.to_thread(credit_api),
                })
        except Exception as exc:  # noqa: BLE001
            logger.debug("uifeed : %s", exc)
