"""Le monde à la voix et au brief (OSIRIS, phase 5) : l'outil `monde`, la maison réglée à la main, le panneau du brief.

Sans réseau : `reseau.ouvrir` sert les extraits de `osint/fixtures/` ; le géocodage est un faux Open-Meteo.

    cd core && .venv/bin/python -m jarvis_core.tests monde
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
from pathlib import Path
from urllib import request

FAILS: list[str] = []
FIX = Path(__file__).resolve().parents[4] / "osint" / "fixtures"
GEO_ROISSY = json.dumps({"results": [{"name": "Roissy-en-France", "latitude": 49.0036, "longitude": 2.5167,
                                      "admin1": "Île-de-France", "country": "France"}]}).encode()


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    os.environ.pop("JARVIS_MAISON", None)
    os.environ.pop("JARVIS_MONDE", None)
    from jarvis_core.modules.monde.monde import monde_tools as MT
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.osint import cache, lieux, reseau

    vues: list[str] = []
    panne = {"on": False}

    def faux(req: request.Request, delai: float) -> bytes:
        url = req.full_url
        vues.append(url)
        if panne["on"]:
            raise OSError("réseau coupé")
        for cle, f in (("earthquake.usgs.gov", "usgs_4.5_day.geojson"), ("gdacs.org", "gdacs.xml"),
                       ("firms.modaps", "firms_europe.csv"), ("adsb.lol", "adsb_roissy.json")):
            if cle in url:
                return (FIX / f).read_bytes()
        if "api-adresse.data.gouv.fr" in url:
            if "Inconnue" in url:
                return b'{"features": []}'
            return json.dumps({"features": [{"geometry": {"coordinates": [2.35222, 48.85661]},
                                             "properties": {"score": 0.93}}]}).encode()
        if "geocoding-api.open-meteo.com" in url:
            return GEO_ROISSY if "Roissy" in url else b'{"results": []}'
        raise AssertionError(f"URL inattendue : {url}")

    reseau.ouvrir = faux
    cache.vider()
    scenes: list[dict] = []
    ui_hook.emit = lambda m: None
    ui_hook.show = lambda kind, **d: scenes.append({"kind": kind, **d}) or True
    tmp = Path(tempfile.mkdtemp())
    lieux.REGLAGE = tmp / "monde.json"

    def appel(**a) -> tuple[dict, bool]:
        r = asyncio.run(MT.monde.handler(a))
        txt = r["content"][0]["text"]
        try:
            return json.loads(txt), bool(r.get("is_error"))
        except ValueError:
            return {"texte": txt}, bool(r.get("is_error"))

    print("1. La maison : jamais par adresse IP")
    check("sans réglage, pas de maison", lieux.maison() is None)
    check("aucune requête de géolocalisation partie", not any("ip" in u.split("/")[2] for u in vues), str(vues))
    d, err = appel(quoi="avions")
    check("avions sans maison : refus qui explique le réglage", err and "monde.json" in d["texte"] and "IP" in d["texte"], str(d))
    lieux.REGLAGE.write_text(json.dumps({"maison": {"lat": 49.0101, "lon": 2.5501, "nom": "la maison"}}))
    check("maison lue dans monde.json", lieux.maison() == {"lat": 49.0101, "lon": 2.5501, "nom": "la maison"})
    os.environ["JARVIS_MAISON"] = "48.85,2.35"
    check("JARVIS_MAISON prime sur le fichier", lieux.maison()["lat"] == 48.85)
    os.environ.pop("JARVIS_MAISON")
    lieux.REGLAGE.write_text(json.dumps({"maison": {"adresse": "1 place de l'Hôtel de Ville 75004 Paris"}}))   # fictive
    n = len(vues)
    m = lieux.maison()
    check("une adresse est géocodée par la BAN", m and m["lat"] == 48.85661 and any("api-adresse" in u for u in vues[n:]), str(m))
    garde = json.loads(lieux.REGLAGE.read_text())["maison"]
    check("la position est écrite dans le fichier, l'adresse gardée", garde["lat"] == 48.85661 and "adresse" in garde
          and oct(lieux.REGLAGE.stat().st_mode)[-3:] == "600", str(garde))
    n = len(vues)
    lieux.maison()
    check("ensuite plus aucun appel", len(vues) == n)
    lieux.REGLAGE.write_text(json.dumps({"maison": {"adresse": "Rue Inconnue"}}))
    check("adresse introuvable : pas de maison, rien d'inventé", lieux.maison() is None)
    lieux.REGLAGE.write_text(json.dumps({"maison": {"lat": 49.0101, "lon": 2.5501, "nom": "la maison"}}))

    print("2. L'outil monde")
    d, err = appel(quoi="seismes")
    check("séismes : source, heure, éléments", not err and d["seismes"]["source"] == "USGS" and d["seismes"]["total"] == 4, str(d)[:200])
    check("sans liens ni identifiants pour le cerveau", all("url" not in e and "id" not in e for e in d["seismes"]["elements"]))
    check("une fenêtre Séismes", scenes and scenes[-1]["title"] == "Séismes" and scenes[-1]["panels"][0]["type"] == "table")
    d, err = appel(quoi="catastrophes", niveau="orange")
    check("catastrophes orange en cours (cyclone au Mexique)", not err and d["catastrophes"]["total"] == 1
          and d["catastrophes"]["elements"][0]["type"] == "cyclone", str(d)[:200])
    d, err = appel(quoi="avions", rayon_km=20)
    check("avions autour de la maison, du plus proche", not err and d["avions"]["total"] >= 1 and d["autour_de"] == "la maison"
          and d["avions"]["elements"][0]["distance_km"] <= d["avions"]["elements"][-1]["distance_km"], str(d)[:300])
    check("pas de coordonnées de la maison dans la réponse", "49.0101" not in json.dumps(d) and "2.5501" not in json.dumps(d))
    d, err = appel(quoi="avions", lieu="Roissy")
    check("un lieu nommé passe par le géocodage", not err and d["autour_de"].startswith("Roissy-en-France"), str(d)[:200])
    d, err = appel(quoi="avions", lieu="Nullepart")
    check("lieu inconnu dit tel quel", err and "lieu inconnu" in d["texte"])
    d, err = appel(quoi="incendies")
    check("feux à 100 km de la maison par défaut", not err and all(f["distance_km"] <= 100 for f in d["incendies"]["elements"]), str(d)[:200])

    print("3. Le brief du matin")
    ligne, panneau = MT.pour_le_brief()
    check("une ligne « Le monde cette nuit »", ligne.startswith("Le monde cette nuit :"), ligne)
    check("séismes forts et alertes comptés", "séisme(s) M5,5+" in ligne and "alerte(s) GDACS" in ligne, ligne)
    check("feux près de la maison", "à moins de 50 km de la maison" in ligne, ligne)
    check("un panneau liste pour la scène", panneau and panneau["type"] == "list" and panneau["items"], str(panneau))
    cache.vider()
    panne["on"] = True
    ligne, panneau = MT.pour_le_brief()
    check("source en panne : on le dit au lieu d'inventer", "USGS n'a pas répondu" in ligne and "GDACS n'a pas répondu" in ligne
          and "NASA FIRMS n'a pas répondu" in ligne, ligne)
    check("rien d'inventé dans le panneau", panneau["items"] == ["Rien de notable dans les sources qui ont répondu."])
    panne["on"] = False
    os.environ["JARVIS_MONDE"] = "0"
    check("JARVIS_MONDE=0 : rien au brief", MT.pour_le_brief() == ("", None))
    d, err = appel(quoi="seismes")
    check("JARVIS_MONDE=0 : l'outil refuse", err)
    os.environ.pop("JARVIS_MONDE")

    print("4. Rangement")
    from jarvis_core.brain import missions
    from jarvis_core.socle.registre import modules
    check("module Monde, en lecture", modules.risque("monde") == modules.LECTURE and modules.module_de("monde").destination == "monde")
    check("pas dans les missions (il prend la scène)", "monde" not in missions.outils_mission())

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'TOUT VERT'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
