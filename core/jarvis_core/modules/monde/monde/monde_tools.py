"""Le monde extérieur à la voix (OSIRIS, phase 5 ; 14/10) : séismes, catastrophes, feux, avions, et le résumé de la nuit.

Les données viennent du paquet `osint/` (sources publiques sans clé, liste blanche d'hôtes, rien d'inventé) ; ici on les
choisit, on les montre en fenêtres et on les rend au cerveau avec leur source et leur fraîcheur. Lecture seule : rien
ne part sur le téléphone et aucune action n'est déclenchée sur une donnée du monde.

« Autour de la maison » utilise la position réglée à la main (`osint/lieux.py`), jamais une géolocalisation par IP.
JARVIS_MONDE=0 coupe l'outil et le panneau du brief.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

QUOI = ("salle", "resume", "seismes", "catastrophes", "incendies", "avions")
COUCHES = ("seismes", "catastrophes", "feux", "avions")
SANS_MAISON = ("position de la maison non réglée : dis-le, propose un lieu nommé (« autour de Lyon ») ou le réglage "
               "~/.config/jarvis/monde.json (lat, lon) ; jamais de géolocalisation par adresse IP")


def actif() -> bool:
    return os.environ.get("JARVIS_MONDE", "1").strip() != "0"


def _heure(iso: str | None) -> str:
    if not iso:
        return "?"
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d/%m %H:%M")
    except ValueError:
        return iso


def _etat(r: dict[str, Any]) -> str:
    """« USGS, lu à 13:02 » ou « USGS injoignable (données d'il y a 2 h) » ou « USGS injoignable »."""
    if r.get("maj") is None:
        return f"{r['source']} injoignable"
    if r.get("perime"):
        return f"{r['source']} injoignable (données d'il y a {r['age_s'] // 60} min)"
    return f"{r['source']}, lu à {_heure(r['maj'])}"


# ── Les lectures (bloquantes : appelées dans un thread) ─────────────────────────────────────────────────────────────
def _seismes(centre: dict[str, Any] | None, rayon: float | None, periode: str, mag: float) -> tuple[dict, dict]:
    from jarvis_core import osint

    r = osint.seismes(min_magnitude=mag, periode=periode, autour=(centre["lat"], centre["lon"]) if centre else None,
                      rayon_km=rayon if centre else None, limite=12)
    lignes = [[f"M{s['magnitude']}", s["lieu"], _heure(s["heure"])] + ([f"{s['distance_km']} km"] if centre else [])
              for s in r["elements"]]
    panneau = {"type": "table", "title": f"Séismes M{mag:g}+", "subtitle": _etat(r), "zone": "R",
               "columns": ["Magnitude", "Où", "Quand"] + (["Distance"] if centre else []), "rows": lignes}
    return r, panneau


def _catastrophes(centre: dict[str, Any] | None, rayon: float | None, niveau: str) -> tuple[dict, dict]:
    from jarvis_core import osint

    r = osint.catastrophes(niveau_min=niveau, autour=(centre["lat"], centre["lon"]) if centre else None,
                           rayon_km=rayon if centre else None, limite=12)
    lignes = [[c["niveau"], c["type"], c["pays"] or c["titre"], _heure(c["debut"])] for c in r["elements"]]
    panneau = {"type": "table", "title": "Catastrophes en cours (GDACS)", "subtitle": _etat(r), "zone": "R",
               "columns": ["Alerte", "Type", "Où", "Depuis"], "rows": lignes}
    return r, panneau


def _incendies(centre: dict[str, Any] | None, rayon: float | None) -> tuple[dict, dict]:
    from jarvis_core import osint

    r = osint.incendies(region="europe", autour=(centre["lat"], centre["lon"]) if centre else None,
                        rayon_km=rayon if centre else None, limite=12)
    lignes = [[f"{f['lat']:.2f}, {f['lon']:.2f}", f"{f['date']} {f['heure_utc']} UTC", f["confiance"],
               f"{f['puissance_mw']:g} MW" if f["puissance_mw"] is not None else "?"]
              + ([f"{f['distance_km']} km"] if "distance_km" in f else []) for f in r["elements"]]
    panneau = {"type": "table", "title": "Feux détectés par satellite (24 h)", "subtitle": _etat(r), "zone": "R",
               "columns": ["Position", "Vu", "Confiance", "Puissance"] + (["Distance"] if centre else []), "rows": lignes}
    return r, panneau


def _avions(centre: dict[str, Any], rayon: float) -> tuple[dict, dict]:
    from jarvis_core import osint

    r = osint.avions(centre["lat"], centre["lon"], rayon_km=rayon, limite=15)
    lignes = [[a["vol"] or a["immat"] or a["hex"], a["type"] or "?",
               "au sol" if a["au_sol"] else f"{a['altitude_m']} m" if a["altitude_m"] is not None else "?",
               f"{a['vitesse_kmh']} km/h" if a["vitesse_kmh"] is not None else "?", f"{a['distance_km']} km"]
              for a in r["elements"]]
    panneau = {"type": "table", "title": f"Avions à {rayon:g} km de {centre['nom']}", "subtitle": _etat(r), "zone": "R",
               "columns": ["Vol", "Appareil", "Altitude", "Vitesse", "Distance"], "rows": lignes}
    return r, panneau


def resume(centre: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Le monde depuis hier : séismes forts, catastrophes orange et rouges, feux près de la maison (si réglée)."""
    s, ps = _seismes(None, None, "jour", 5.5)
    c, pc = _catastrophes(None, None, "orange")
    out: dict[str, Any] = {"seismes": s, "catastrophes": c}
    panneaux = [pc, ps]
    if centre:
        f, pf = _incendies(centre, 50)
        out["feux_pres_de_la_maison"] = f
        pf["title"] = "Feux à moins de 50 km"
        panneaux.append(pf)
    return out, panneaux


def _scene(titre: str, panneaux: list[dict[str, Any]]) -> None:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    prets = [x for x in (_prepare(p) for p in panneaux) if not isinstance(x, str)]
    if prets and ui_hook.emit is not None:
        ui_hook.show("display", title=titre, subtitle=datetime.now().strftime("%d/%m · %H:%M"), mode="replace", panels=prets)


def _compact(r: dict[str, Any]) -> dict[str, Any]:
    """Pour le cerveau : la fraîcheur et les éléments, sans les liens ni les identifiants."""
    garder = {k: v for k, v in r.items() if k in ("source", "maj", "perime", "erreur", "total", "donnee_a")}
    garder["elements"] = [{k: v for k, v in e.items() if k not in ("url", "lien", "id", "hex")} for e in r.get("elements") or []]
    return garder


# ── La salle de situation (vue globe de l'interface, relais GET /monde/situation.json) ────────────────────────────
def _etat_couche(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("source", "maj", "perime", "erreur", "total")}


def situation() -> dict[str, Any]:
    """Toutes les couches du globe d'un coup, chacune avec sa source et sa fraîcheur (le cache borne les appels)."""
    from jarvis_core import osint
    from jarvis_core.socle.securite.privacy import confidential

    prive = confidential()                  # présentation ou tournage : rien qui situe la maison à l'écran
    m = None if prive else osint.lieux.maison()
    s = osint.seismes(min_magnitude=2.5, periode="jour", limite=400)
    c = osint.catastrophes(niveau_min="vert", limite=200)
    f = osint.incendies(region="europe", limite=600)
    couches: dict[str, Any] = {
        "seismes": {**_etat_couche(s), "points": [{"lat": x["lat"], "lon": x["lon"], "mag": x["magnitude"], "lieu": x["lieu"],
                                                    "heure": x["heure"], "tsunami": x["tsunami"]} for x in s["elements"]]},
        "catastrophes": {**_etat_couche(c), "points": [{"lat": x["lat"], "lon": x["lon"], "type": x["type"], "niveau": x["niveau"],
                                                         "titre": x["titre"], "pays": x["pays"], "debut": x["debut"]}
                                                        for x in c["elements"]]},
        "feux": {**_etat_couche(f), "points": [{"lat": x["lat"], "lon": x["lon"], "mw": x["puissance_mw"], "confiance": x["confiance"],
                                                 "nuit": x["nuit"]} for x in f["elements"]]},
    }
    if m:
        a = osint.avions(m["lat"], m["lon"], rayon_km=150, limite=150)
        couches["avions"] = {**_etat_couche(a), "points": [
            {"lat": x["lat"], "lon": x["lon"], "vol": x["vol"] or x["immat"] or x["hex"], "type": x["type"], "au_sol": x["au_sol"],
             "alt": x["altitude_m"], "cap": x["cap"], "vitesse": x["vitesse_kmh"], "dist": x["distance_km"], "urgence": x["urgence"]}
            for x in a["elements"]]}
    else:
        couches["avions"] = {"source": "adsb.lol", "maj": None, "perime": True,
                             "erreur": "masqué pendant une présentation" if prive else "position de la maison non réglée",
                             "total": 0, "points": []}
    return {"maj": datetime.now().astimezone().isoformat(timespec="seconds"),
            "maison": {"lat": m["lat"], "lon": m["lon"], "nom": m["nom"]} if m else None, "couches": couches}


def resume_salle(sit: dict[str, Any]) -> dict[str, Any]:
    """Ce que le cerveau dit en ouvrant la salle : les comptes, ce qui est grave, ce qui ne répond pas (sans coordonnées)."""
    c = sit["couches"]
    graves = [f"{x['type']} {x['niveau']} · {x['pays'] or x['titre']}" for x in c["catastrophes"]["points"] if x["niveau"] == "rouge"]
    forts = [f"M{x['mag']} {x['lieu']}" for x in c["seismes"]["points"] if x["mag"] >= 6]
    return {"couches": {k: {"total": v["total"], "source": v["source"], "maj": v["maj"], "perime": v["perime"],
                            "erreur": v["erreur"]} for k, v in c.items()},
            "alertes_rouges": graves[:5], "seismes_m6": forts[:5],
            "urgences_avions": [x["vol"] for x in c["avions"]["points"] if x.get("urgence")][:3]}


# ── Le brief du matin ───────────────────────────────────────────────────────────────────────────────────────────────
def pour_le_brief() -> tuple[str, dict[str, Any] | None]:
    """(une ligne pour le brief, un panneau « Le monde cette nuit ») ; la ligne dit quelle source n'a pas répondu."""
    from jarvis_core import osint

    if not actif():
        return "", None
    m = osint.lieux.maison()
    out, _ = resume(m)
    morceaux, items = [], []
    s, c = out["seismes"], out["catastrophes"]
    for nom, r in (("séismes", s), ("catastrophes", c)):
        if r.get("maj") is None:
            morceaux.append(f"{r['source']} n'a pas répondu ({nom} inconnus)")
    if s.get("maj") is not None:
        fort = s["elements"][:3]
        morceaux.append(f"{s['total']} séisme(s) M5,5+ en 24 h" + (" : " + " ; ".join(
            f"M{x['magnitude']} {x['lieu']}" for x in fort) if fort else ""))
        items += [f"Séisme M{x['magnitude']} · {x['lieu']}" for x in fort]
    if c.get("maj") is not None:
        graves = c["elements"][:4]
        morceaux.append(f"{c['total']} alerte(s) GDACS orange ou rouge en cours" + (" : " + " ; ".join(
            f"{x['type']} {x['niveau']} {x['pays'] or x['titre']}" for x in graves) if graves else ""))
        items += [f"{x['type'].capitalize()} {x['niveau']} · {x['pays'] or x['titre']}" for x in graves]
    f = out.get("feux_pres_de_la_maison")
    if f is not None:
        if f.get("maj") is None:
            morceaux.append("NASA FIRMS n'a pas répondu (feux près de la maison inconnus)")
        else:
            morceaux.append(f"{f['total']} feu(x) détecté(s) à moins de 50 km de la maison")
            items += [f"Feu à {x['distance_km']} km ({x['confiance']})" for x in f["elements"][:3]]
    ligne = "Le monde cette nuit : " + ". ".join(morceaux) + "." if morceaux else ""
    panneau = {"type": "list", "title": "Le monde cette nuit", "zone": "B",
               "items": items or ["Rien de notable dans les sources qui ont répondu."]}
    return ligne, panneau


# ── L'outil ─────────────────────────────────────────────────────────────────────────────────────────────────────────
@tool(
    "monde",
    "Le MONDE EXTÉRIEUR en données publiques fiables, avec leur source et leur heure (pas la recherche web pour ça) : "
    "quoi = seismes (USGS ; « il y a eu un tremblement de terre ? »), catastrophes (alertes GDACS en cours : cyclones, "
    "inondations, volcans, séismes graves), incendies (feux vus par satellite en Europe, 24 h, NASA FIRMS), avions "
    "(« quels avions au-dessus de la maison / de Lyon ? » : vol, appareil, altitude ; le globe animé reste flight_map), "
    "resume (le monde depuis hier), salle (la SALLE DE SITUATION : le globe avec toutes les couches à l'écran, « ouvre la "
    "salle de situation », « montre-moi le monde » ; `couches` : seismes, catastrophes, feux, avions ; `lieu` centre le "
    "globe). `lieu` : une ville (vide = la maison) ; `rayon_km` : autour du lieu ; `periode` "
    "(séismes) : heure, jour, semaine ; `magnitude_min` (séismes, 4.5 par défaut) ; `niveau` (catastrophes) : vert, "
    "orange, rouge. Montre une fenêtre. RÈGLES : dis la source et l'heure de la donnée en une phrase ; si une source "
    "n'a pas répondu ou est périmée, DIS-LE au lieu de deviner ; lecture seule : tu n'alertes personne et ne "
    "déclenches rien sur une donnée du monde ; ne lis jamais de coordonnées à voix haute, donne les lieux et distances.",
    {"type": "object", "properties": {
        "quoi": {"type": "string", "enum": list(QUOI)},
        "couches": {"type": "array", "items": {"type": "string", "enum": list(COUCHES)}},
        "lieu": {"type": "string"},
        "rayon_km": {"type": "number", "minimum": 1, "maximum": 2000},
        "periode": {"type": "string", "enum": ["heure", "jour", "semaine"]},
        "magnitude_min": {"type": "number", "minimum": 0, "maximum": 9},
        "niveau": {"type": "string", "enum": ["vert", "orange", "rouge"]},
    }, "required": ["quoi"], "additionalProperties": False},
)
async def monde(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core import osint

    if not actif():
        return _text("le module monde est coupé (JARVIS_MONDE=0)", error=True)
    quoi = str(a.get("quoi") or "resume")
    if quoi not in QUOI:
        return _text(f"quoi inconnu : {quoi} ({', '.join(QUOI)})", error=True)
    lieu = str(a.get("lieu") or "").strip()
    try:
        centre = await asyncio.to_thread(osint.lieux.ou, lieu)
    except Exception as exc:  # noqa: BLE001 — géocodage injoignable
        return _text(f"lieu « {lieu} » : {exc}", error=True)
    if lieu and centre is None:
        return _text(f"lieu inconnu : {lieu}", error=True)
    rayon = float(a["rayon_km"]) if a.get("rayon_km") else None
    if quoi == "salle":
        from jarvis_core.socle.util import ui_hook

        couches = [x for x in (a.get("couches") or COUCHES) if x in COUCHES] or list(COUCHES)
        sit = await asyncio.to_thread(situation)
        focus = {"lat": centre["lat"], "lon": centre["lon"], "nom": centre["nom"]} if centre and lieu else None
        if sit["maison"] is None and not lieu:
            focus = None
        if ui_hook.emit is not None:
            ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
        ui_hook.show("monde", couches=couches, focus=focus, situation=sit)
        sortie = resume_salle(sit)
        if sit["maison"] is None:
            raison = sit["couches"]["avions"]["erreur"]
            sortie["note"] = "avions et zone maison absents : " + (raison if raison.startswith("masqué") else SANS_MAISON)
        return _text(json.dumps(sortie, ensure_ascii=False) + "\n\n[La salle de situation est à l'écran (globe, couches, "
                     "fil des évènements). Dis en deux phrases ce qui compte : le plus grave, le plus proche, et la source "
                     "qui ne répond pas s'il y en a une.]")
    try:
        if quoi == "avions":
            if centre is None:
                return _text(SANS_MAISON, error=True)
            r, p = await asyncio.to_thread(_avions, centre, min(rayon or 30, 460))
            sortie, panneaux = {"avions": _compact(r)}, [p]
        elif quoi == "seismes":
            mag = float(a.get("magnitude_min") if a.get("magnitude_min") is not None else 4.5)
            r, p = await asyncio.to_thread(_seismes, centre if (lieu or rayon) else None, rayon,
                                           str(a.get("periode") or "jour"), mag)
            sortie, panneaux = {"seismes": _compact(r)}, [p]
        elif quoi == "catastrophes":
            r, p = await asyncio.to_thread(_catastrophes, centre if (lieu or rayon) else None, rayon,
                                           str(a.get("niveau") or "orange"))
            sortie, panneaux = {"catastrophes": _compact(r)}, [p]
        elif quoi == "incendies":
            r, p = await asyncio.to_thread(_incendies, centre, rayon or (100 if centre else None))
            sortie, panneaux = {"incendies": _compact(r)}, [p]
        else:
            out, panneaux = await asyncio.to_thread(resume, centre)
            sortie = {k: _compact(v) for k, v in out.items()}
    except ValueError as exc:
        return _text(str(exc), error=True)
    if (lieu or rayon or quoi in ("avions", "incendies")) and centre is None and quoi != "resume":
        sortie["note"] = SANS_MAISON
    if quoi == "resume" and centre is None:
        sortie["note"] = "feux près de la maison non cherchés : " + SANS_MAISON
    if centre:
        sortie["autour_de"] = centre["nom"]
    _scene({"resume": "Le monde", "seismes": "Séismes", "catastrophes": "Catastrophes", "incendies": "Feux",
            "avions": "Avions"}[quoi], panneaux)
    return _text(json.dumps(sortie, ensure_ascii=False))


@tool(
    "monde_lire",
    "Lire la situation du monde depuis hier en travail de fond, sans fenêtre : séismes forts (USGS), catastrophes orange "
    "et rouges (GDACS), feux près de la maison (NASA FIRMS), chacun avec sa source et son heure. Une source dont `maj` est "
    "vide n'a pas répondu : le dire au lieu de deviner. Lecture seule.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def monde_lire(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core import osint

    if not actif():
        return _text("le module monde est coupé (JARVIS_MONDE=0)", error=True)
    centre = osint.lieux.maison()
    out, _panneaux = await asyncio.to_thread(resume, centre)
    sortie: dict[str, Any] = {}
    for nom, r in out.items():
        c = _compact(r)                     # sans coordonnées : un feu « à 12 km » avec sa position situerait la maison
        c["elements"] = [{k: v for k, v in e.items() if k not in ("lat", "lon")} for e in c["elements"]]
        sortie[nom] = c
    if centre is None:
        sortie["note"] = "feux près de la maison non cherchés : position de la maison non réglée"
    return _text(json.dumps(sortie, ensure_ascii=False))


MONDE_TOOLS = [monde, monde_lire]

__all__ = ["COUCHES", "MONDE_TOOLS", "actif", "pour_le_brief", "resume", "resume_salle", "situation"]
