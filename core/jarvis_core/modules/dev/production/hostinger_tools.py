"""Santé du VPS par l'API Hostinger (+ conteneurs Docker par SSH si configuré).

API publique Hostinger (https://developers.hostinger.com) : jeton personnel
créé dans hPanel → Profil → API, à mettre dans core/.env :
  HOSTINGER_API_TOKEN=…   (et JARVIS_HOSTINGER_VM_ID si plusieurs VPS)
Lecture seule : état, ressources, courbes CPU / mémoire / disque / trafic sur
24 h, uptime. Les redémarrages restent dans l'outil `vps` (confirmation).
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib import parse, request

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text

API = "https://developers.hostinger.com"


def _get(path: str, **params: str) -> Any:
    url = API + path + ("?" + parse.urlencode(params) if params else "")
    req = request.Request(url, headers={"Authorization": f"Bearer {os.environ['HOSTINGER_API_TOKEN'].strip()}",
                                        "Accept": "application/json", "User-Agent": "jarvis-os"})
    with request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"null")


def _series(block: Any) -> list[float]:
    """{"unit": …, "usage": {"<timestamp>": valeur}} → valeurs triées dans le temps."""
    usage = (block or {}).get("usage") if isinstance(block, dict) else None
    if not isinstance(usage, dict):
        return []
    return [float(v) for _, v in sorted(usage.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else kv[0])
            if isinstance(v, (int, float))]


def _health() -> dict[str, Any]:
    vms = _get("/api/vps/v1/virtual-machines")
    vms = vms.get("data", vms) if isinstance(vms, dict) else vms
    want = os.environ.get("JARVIS_HOSTINGER_VM_ID", "").strip()
    vm = next((v for v in vms if str(v.get("id")) == want), None) if want else None
    vm = vm or (vms[0] if vms else None)
    if vm is None:
        return {"erreur": "aucun VPS sur ce compte"}
    now = datetime.now(timezone.utc)
    met = _get(f"/api/vps/v1/virtual-machines/{vm['id']}/metrics",
               date_from=(now - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ"),
               date_to=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    met = met.get("data", met) if isinstance(met, dict) and "data" in met else (met or {})
    mem_mb, disk_mb = float(vm.get("memory") or 0), float(vm.get("disk") or 0)
    cpu = _series(met.get("cpu_usage"))
    ram = [v / 1048576 / mem_mb * 100 for v in _series(met.get("ram_usage"))] if mem_mb else []
    disk = [v / 1048576 / disk_mb * 100 for v in _series(met.get("disk_space"))] if disk_mb else []
    up = _series(met.get("uptime"))
    unit_ms = str((met.get("uptime") or {}).get("unit", "")).startswith("milli")
    tin, tout = _series(met.get("incoming_traffic")), _series(met.get("outgoing_traffic"))
    ip = next((a.get("address") for a in vm.get("ipv4") or [] if isinstance(a, dict)), "")

    def last(s: list[float]) -> float | None:
        return round(s[-1], 1) if s else None

    return {
        "nom": vm.get("hostname") or f"VPS {vm['id']}", "etat": vm.get("state"), "plan": vm.get("plan") or "",
        "ip": ip, "cpus": vm.get("cpus"), "memoire_go": round(mem_mb / 1024, 1), "disque_go": round(disk_mb / 1024),
        "systeme": (vm.get("template") or {}).get("name", "") if isinstance(vm.get("template"), dict) else "",
        "cpu": last(cpu), "cpu_max_24h": round(max(cpu), 1) if cpu else None, "ram": last(ram), "disque": last(disk),
        "uptime_jours": round(up[-1] / (86_400_000 if unit_ms else 86_400), 1) if up else None,
        "trafic_24h_go": round((sum(tin) + sum(tout)) / 1e9, 2) if tin or tout else None,
        "courbes": {"cpu": [round(v, 1) for v in cpu[-96:]], "ram": [round(v, 1) for v in ram[-96:]]},
    }


async def _containers() -> list[dict[str, str]]:
    from jarvis_core.modules.dev.projets.dev_tools import _ssh_base

    base = _ssh_base()
    if base is None:
        return []
    code, out = await _run(*base, "docker ps -a --format '{{.Names}}|{{.Status}}'", timeout=15, limit=8000)
    if code != 0:
        return []
    rows = [l.split("|", 1) for l in out.strip().splitlines() if "|" in l]
    return [{"nom": n, "statut": s, "ok": s.startswith("Up") and "unhealthy" not in s} for n, s in rows]


@tool(
    "vps_health",
    "L'état de santé du VPS de production (hébergé chez Hostinger) : en ligne ou non, processeur, mémoire, disque, "
    "trafic et courbes sur 24 h, depuis combien de temps il tourne, et l'état des conteneurs (services). « Comment va "
    "mon VPS ? », « état de santé du serveur ». Une fenêtre s'affiche. Résume en 3 ou 4 phrases : ce qui va, puis ce "
    "qui mérite l'attention (CPU ou mémoire au-dessus de 80 %, disque au-dessus de 85 %, conteneur arrêté). "
    "Pour logs ou redémarrage d'un service → vps.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def vps_health(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if not os.environ.get("HOSTINGER_API_TOKEN", "").strip():
        return _text("l'API Hostinger n'est pas reliée : il faut HOSTINGER_API_TOKEN (hPanel → Profil → API) dans core/.env.",
                     error=True)
    try:
        h, ct = await asyncio.gather(asyncio.to_thread(_health), _containers())
    except Exception as exc:  # noqa: BLE001
        return _text(f"API Hostinger : {str(exc)[:200]}", error=True)
    h["conteneurs"] = ct
    alerts = [f"{lab} à {h[k]} %" for k, lab, lim in (("cpu", "processeur", 80), ("ram", "mémoire", 80), ("disque", "disque", 85))
              if (h.get(k) or 0) > lim]
    alerts += [f"{c['nom']} : {c['statut']}" for c in ct if not c["ok"]]
    if h.get("etat") not in (None, "running"):
        alerts.insert(0, f"le VPS est « {h['etat']} »")
    h["alertes"] = alerts
    ui_hook.show("vps", **h)
    h.pop("courbes", None)
    return _text(json.dumps(h, ensure_ascii=False))


HOSTINGER_TOOLS = [vps_health]

__all__ = ["HOSTINGER_TOOLS"]
