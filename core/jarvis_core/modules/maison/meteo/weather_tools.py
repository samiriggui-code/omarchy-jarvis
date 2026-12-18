"""Outil météo : prévisions fiables, pas une recherche web.

Open-Meteo (gratuit, sans clé) ; repli sur wttr.in si Open-Meteo est saturé.
Lieu : une ville nommée (géocodage Open-Meteo) ou, par défaut, la maison réglée une
fois dans ~/.config/jarvis/monde.json (osint/lieux.py). Jamais de position par adresse IP.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import date, timedelta
from typing import Any
from urllib import parse, request

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

_UA = {"User-Agent": "jarvis-os/1.0 (assistant local)"}
_maintenant: tuple[float, dict[str, Any] | None] = (0.0, None)
MAINTENANT_TTL_S = 600.0
WMO = {0: "ciel dégagé", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert", 45: "brouillard", 48: "brouillard givrant",
       51: "bruine légère", 53: "bruine", 55: "bruine forte", 61: "pluie faible", 63: "pluie", 65: "forte pluie",
       71: "neige faible", 73: "neige", 75: "forte neige", 80: "averses", 81: "averses", 82: "fortes averses",
       95: "orages", 96: "orages avec grêle", 99: "orages avec grêle"}


def _get(url: str) -> Any:
    with request.urlopen(request.Request(url, headers=_UA), timeout=10) as r:
        return json.loads(r.read())


def _locate(place: str) -> tuple[float, float, str]:
    if place:
        d = _get("https://geocoding-api.open-meteo.com/v1/search?" + parse.urlencode({"name": place, "count": 1, "language": "fr"}))
        if not d.get("results"):
            raise ValueError(f"lieu inconnu : {place}")
        r = d["results"][0]
        return r["latitude"], r["longitude"], r["name"]
    from jarvis_core.osint import lieux

    m = lieux.maison()
    if not m:
        raise ValueError("la maison n'est pas réglée (~/.config/jarvis/monde.json, « ville ») : dites une ville")
    return m["lat"], m["lon"], m["nom"]


def maintenant_maison() -> dict[str, Any] | None:
    """Température et ciel du moment à la maison, pour l'horloge de l'interface (relu au plus toutes les 10 min).

    None si la maison n'est pas réglée : l'interface n'affiche alors pas de météo plutôt qu'une position devinée.
    """
    global _maintenant
    if _maintenant[1] is not None and time.monotonic() - _maintenant[0] < MAINTENANT_TTL_S:
        return _maintenant[1]
    try:
        lat, lon, nom = _locate("")
    except ValueError:
        return None
    d = _get("https://api.open-meteo.com/v1/forecast?" + parse.urlencode({
        "latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code"}))
    cur = d.get("current") or {}
    val = {"t": cur.get("temperature_2m"), "code": cur.get("weather_code"), "city": nom}
    _maintenant = (time.monotonic(), val)
    return val


def _open_meteo(lat: float, lon: float, days: int) -> list[dict[str, Any]]:
    d = _get("https://api.open-meteo.com/v1/forecast?" + parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": days,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,wind_speed_10m_max",
    }))
    if d.get("error"):
        raise RuntimeError(d.get("reason", "open-meteo"))
    x = d["daily"]
    return [{"date": x["time"][i], "ciel": WMO.get(x["weather_code"][i], "?"),
             "min": round(x["temperature_2m_min"][i]), "max": round(x["temperature_2m_max"][i]),
             "pluie_%": x["precipitation_probability_max"][i], "pluie_mm": x["precipitation_sum"][i],
             "vent_kmh": round(x["wind_speed_10m_max"][i])} for i in range(len(x["time"]))]


def _detail(lat: float, lon: float) -> dict[str, Any]:
    """Détail pour la fenêtre météo de l'interface : maintenant, 24 h, 7 jours."""
    d = _get("https://api.open-meteo.com/v1/forecast?" + parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7, "forecast_hours": 24,
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,wind_gusts_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,wind_gusts_10m_max",
    }))
    if d.get("error"):
        raise RuntimeError(d.get("reason", "open-meteo"))
    return {"current": d["current"], "hourly": d["hourly"], "daily": d["daily"]}


def _wttr(lat: float, lon: float, days: int) -> list[dict[str, Any]]:
    d = _get(f"https://wttr.in/{lat:.3f},{lon:.3f}?format=j1&lang=fr")
    out = []
    for w in d.get("weather", [])[:days]:
        h = w.get("hourly", [{}])[4] if len(w.get("hourly", [])) > 4 else {}
        desc = (h.get("lang_fr") or h.get("weatherDesc") or [{}])[0].get("value", "?")
        out.append({"date": w["date"], "ciel": desc, "min": int(w["mintempC"]), "max": int(w["maxtempC"]),
                    "pluie_%": max(int(x.get("chanceofrain", 0)) for x in w.get("hourly", [{}])),
                    "vent_kmh": max(int(x.get("windspeedKmph", 0)) for x in w.get("hourly", [{}]))})
    return out


@tool(
    "weather",
    "Prévisions météo FIABLES (jamais la recherche web pour la météo). `place` : une ville "
    "(vide = la maison). `days` : 1 = aujourd'hui, 2 = jusqu'à demain, jusqu'à 7.",
    {
        "type": "object",
        "properties": {"place": {"type": "string"}, "days": {"type": "integer", "minimum": 1, "maximum": 7}},
        "additionalProperties": False,
    },
)
async def weather(a: dict[str, Any]) -> dict[str, Any]:
    days = int(a.get("days") or 2)
    try:
        lat, lon, name = await asyncio.to_thread(_locate, str(a.get("place") or "").strip())
    except Exception as exc:  # noqa: BLE001
        return _text(f"lieu introuvable : {exc}", error=True)
    try:
        rows, src = await asyncio.to_thread(_open_meteo, lat, lon, days), "open-meteo"
    except Exception:  # noqa: BLE001 — Open-Meteo saturé : repli
        try:
            rows, src = await asyncio.to_thread(_wttr, lat, lon, min(days, 3)), "wttr.in"
        except Exception as exc:  # noqa: BLE001
            return _text(f"météo indisponible : {exc}", error=True)
    # La demande s'agrandit en fenêtre météo dans l'interface (si elle est là).
    from jarvis_core.socle.util import ui_hook

    if src == "open-meteo":
        try:
            ui_hook.show("weather", place=name, **(await asyncio.to_thread(_detail, lat, lon)))
        except Exception:  # noqa: BLE001 — la fenêtre est un bonus
            pass
    today = date.today()
    for r in rows:
        d = date.fromisoformat(r["date"])
        r["jour"] = "aujourd'hui" if d == today else "demain" if d == today + timedelta(days=1) else d.strftime("%A %d")
    return _text(json.dumps({"lieu": name, "source": src, "jours": rows}, ensure_ascii=False))


WEATHER_TOOLS = [weather]

__all__ = ["WEATHER_TOOLS"]
