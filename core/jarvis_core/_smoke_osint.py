"""Le monde extérieur (OSIRIS, phase 3) : quatre sources publiques, liste blanche, fraîcheur, rien d'inventé.

Sans réseau : `reseau.ouvrir` est remplacé par un faux qui sert les extraits de `osint/fixtures/` et note chaque requête.

    cd core && .venv/bin/python -m jarvis_core._smoke_osint
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib import request

FAILS: list[str] = []
FIX = Path(__file__).parent / "osint" / "fixtures"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core import osint
    from jarvis_core.osint import cache, reseau

    vues: list[request.Request] = []
    panne = {"on": False}

    def faux(req: request.Request, delai: float) -> bytes:
        vues.append(req)
        if panne["on"]:
            raise OSError("réseau coupé")
        url = req.full_url
        if "earthquake.usgs.gov" in url:
            return (FIX / "usgs_4.5_day.geojson").read_bytes()
        if "gdacs.org" in url:
            return (FIX / "gdacs.xml").read_bytes()
        if "firms.modaps" in url:
            return (FIX / "firms_europe.csv").read_bytes()
        if "adsb.lol" in url:
            return (FIX / "adsb_roissy.json").read_bytes()
        raise AssertionError(f"URL inattendue : {url}")

    reseau.ouvrir = faux
    cache.vider()

    print("1. Liste blanche et en-têtes honnêtes")
    for mauvaise in ("http://earthquake.usgs.gov/x", "https://ip-api.com/json", "https://exemple.fr/",
                     "https://user:pw@api.adsb.lol/v2", "https://api.adsb.lol:8443/v2"):
        try:
            reseau.lire(mauvaise)
            check(f"refuse {mauvaise}", False)
        except reseau.Refuse:
            check(f"refuse {mauvaise}", True)
    check("aucune requête partie pour les adresses refusées", not vues)

    print("2. Séismes (USGS)")
    s = osint.seismes(min_magnitude=4.5)
    check("source, heure de mise à jour, pas d'erreur", s["source"] == "USGS" and s["maj"] and not s["perime"] and s["erreur"] is None, str(s))
    check("4 séismes, du plus récent au plus ancien", s["total"] == 4 and s["elements"][0]["id"] == "us6000u28y", str(s["total"]))
    check("heure de la donnée USGS", s["donnee_a"] == "2026-10-14T12:44:30+00:00", str(s["donnee_a"]))
    e = s["elements"][0]
    check("champs utiles", e["magnitude"] == 5.9 and e["lieu"] == "Fiji region" and e["profondeur_km"] == 585.1, str(e))
    check("filtre de magnitude", osint.seismes(min_magnitude=5.5)["total"] == 2)
    p = osint.seismes(min_magnitude=4.5, autour=(8.98, -79.52), rayon_km=500)   # Panama City
    check("filtre autour d'un point, avec la distance", p["total"] == 2 and all(x["distance_km"] <= 500 for x in p["elements"]), str(p))
    check("un seul appel réseau grâce au cache", sum("usgs" in r.full_url for r in vues) == 1)

    print("3. Catastrophes (GDACS)")
    c = osint.catastrophes(niveau_min="orange")
    check("orange et en cours seulement : le cyclone", c["total"] == 1 and c["elements"][0]["type"] == "cyclone"
          and c["elements"][0]["niveau"] == "orange" and c["elements"][0]["pays"] == "Mexico", str(c))
    toutes = osint.catastrophes(niveau_min="vert", en_cours=False)
    check("tous niveaux, terminées comprises : 3, plus grave d'abord", toutes["total"] == 3 and toutes["elements"][0]["niveau"] == "orange", str(toutes["total"]))
    check("volcan terminé reconnu", any(x["type"] == "volcan" and not x["en_cours"] for x in toutes["elements"]))

    print("4. Feux (NASA FIRMS)")
    f = osint.incendies()
    check("confiance faible écartée par défaut", f["total"] == 3, str(f["total"]))
    check("le plus puissant d'abord (Grèce)", f["elements"][0]["puissance_mw"] == 48.9 and f["elements"][0]["heure_utc"] == "10:47", str(f["elements"][0]))
    m = osint.incendies(autour=(43.53, 5.45), rayon_km=50, avec_faible_confiance=True)        # Aix-en-Provence
    check("autour d'un point : les 2 feux de Provence, le plus proche d'abord", m["total"] == 2 and m["elements"][0]["distance_km"] < 2, str(m))
    check("puissance absente reste absente (pas de zéro inventé)", any(x["puissance_mw"] is None for x in osint.incendies()["elements"]))

    print("5. Avions (adsb.lol)")
    a = osint.avions(49.0097, 2.5479, rayon_km=25)
    check("4 avions avec position, triés par distance", a["total"] == 4 and a["elements"][0]["au_sol"], str([x["vol"] for x in a["elements"]]))
    vol = next(x for x in a["elements"] if x["vol"] == "AFR112")
    check("unités converties (m, km/h)", vol["altitude_m"] == 1303 and vol["vitesse_kmh"] == 476 and vol["type"] == "A359", str(vol))
    check("rayon en milles nautiques dans l'URL", vues[-1].full_url.endswith("/49.010/2.548/13"), vues[-1].full_url)
    check("filtre au rayon demandé", osint.avions(49.0097, 2.5479, rayon_km=5)["total"] == 2)
    try:
        osint.avions(123, 2)
        check("coordonnées invalides refusées", False)
    except ValueError:
        check("coordonnées invalides refusées", True)

    print("6. En-têtes envoyés")
    ua = {r.get_header("User-agent") for r in vues}
    check("User-Agent honnête et unique", ua == {reseau.UA}, str(ua))
    check("jamais de X-Forwarded-For ni X-Real-IP", not any(r.has_header("X-forwarded-for") or r.has_header("X-real-ip") for r in vues))
    check("HTTPS seulement", all(r.full_url.startswith("https://") for r in vues))

    print("7. Panne : on dit la vérité, on n'invente rien")
    panne["on"] = True
    cache._memo.update({k: (t - 3600, d) for k, (t, d) in cache._memo.items()})      # tout est vieux d'une heure
    s2 = osint.seismes(min_magnitude=4.5)
    check("ancienne donnée gardée, marquée périmée, avec la raison", s2["perime"] and "réseau coupé" in (s2["erreur"] or "")
          and s2["total"] == 4 and s2["age_s"] >= 3600, str({k: s2[k] for k in ("perime", "erreur", "age_s")}))
    cache.vider()
    s3 = osint.seismes(min_magnitude=4.5)
    check("jamais lue + panne : liste vide et erreur, pas de chiffre", s3["total"] == 0 and s3["elements"] == [] and s3["maj"] is None
          and s3["perime"] and s3["erreur"], str(s3))
    check("journal des appels sans paramètre privé", all(len(j) == 4 for j in reseau.JOURNAL) and reseau.JOURNAL[-1][3] == "OSError")
    panne["on"] = False

    print("8. Rapidité")
    cache.vider()
    t = time.perf_counter()
    for _ in range(50):
        osint.seismes(); osint.catastrophes(); osint.incendies(); osint.avions(48.85, 2.35)  # noqa: E702
    check("200 lectures en cache < 1 s", time.perf_counter() - t < 1.0)

    print(f"\n{'TOUT VERT' if not FAILS else str(len(FAILS)) + ' ÉCHEC(S)'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
