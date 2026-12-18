"""Météo sans fuite d'adresse IP (§2.6 de la passation du 2/11).

La maison vient de monde.json (ville géocodée UNE fois par Open-Meteo, position écrite dans le fichier) ;
aucune requête vers un service de position par IP. Sans réseau : les appels sortants sont remplacés par des faux
qui notent chaque URL.

Usage (depuis core/, venv) :
  python -m jarvis_core.tests meteo_maison
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib import request

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def check(label: str, cond: bool, detail: str = "") -> None:
    status = "OK" if cond else "FAIL"
    suffix = f" — {detail}" if detail else ""
    print(f"  [{status}] {label}{suffix}")
    if not cond:
        raise SystemExit(1)


def main() -> None:
    import os

    from jarvis_core.modules.maison.meteo import weather_tools
    from jarvis_core.osint import cache, lieux, reseau

    vues: list[str] = []

    def faux_osint(req: request.Request, delai: float) -> bytes:
        vues.append(req.full_url)
        if "geocoding-api.open-meteo.com" in req.full_url:
            return json.dumps({"results": [{"latitude": 45.764, "longitude": 4.8357, "name": "Lyon"}]}).encode()
        raise AssertionError(f"URL inattendue : {req.full_url}")

    def faux_get(url: str) -> Any:
        vues.append(url)
        if url.startswith("https://api.open-meteo.com/v1/forecast?"):
            return {"current": {"temperature_2m": 12.4, "weather_code": 3}}
        raise AssertionError(f"URL inattendue : {url}")

    reseau.ouvrir = faux_osint
    weather_tools._get = faux_get
    cache.vider()
    ancien_env = os.environ.pop("JARVIS_MAISON", None)
    ancien_reglage = lieux.REGLAGE
    with tempfile.TemporaryDirectory() as d:
        lieux.REGLAGE = Path(d) / "monde.json"
        try:
            print("\n-- maison non réglée : pas de position devinée --")
            weather_tools._maintenant = (0.0, None)
            check("maintenant_maison() rend None", weather_tools.maintenant_maison() is None)
            try:
                weather_tools._locate("")
                check("_locate refuse", False)
            except ValueError as exc:
                check("_locate refuse et dit quoi faire", "monde.json" in str(exc), str(exc))

            print("\n-- ville réglée une fois --")
            lieux.REGLAGE.write_text(json.dumps({"maison": {"ville": "Lyon"}}), encoding="utf-8")
            vue = weather_tools.maintenant_maison()
            check("température et ciel", vue == {"t": 12.4, "code": 3, "city": "Lyon"}, str(vue))
            m = json.loads(lieux.REGLAGE.read_text(encoding="utf-8"))["maison"]
            check("position écrite dans monde.json", m.get("lat") == 45.764 and m.get("lon") == 4.8357, str(m))
            check("monde.json en 600", (lieux.REGLAGE.stat().st_mode & 0o777) == 0o600)
            n_geo = sum("geocoding" in u for u in vues)
            cache.vider()
            weather_tools._locate("")
            check("pas de second géocodage (position relue du fichier)", sum("geocoding" in u for u in vues) == n_geo)

            print("\n-- aucune fuite d'adresse IP --")
            check("aucun service de position par IP", not any(
                h in u for u in vues for h in ("ipapi", "ip-api", "ipinfo", "geoip", "ipwho")), str(vues))
        finally:
            lieux.REGLAGE = ancien_reglage
            if ancien_env is not None:
                os.environ["JARVIS_MAISON"] = ancien_env
    print("\n_smoke_meteo_maison : OK")


if __name__ == "__main__":
    main()
