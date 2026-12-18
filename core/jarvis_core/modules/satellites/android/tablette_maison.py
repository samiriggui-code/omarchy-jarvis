"""La vue « Maison » de la tablette : L'AFFICHAGE seulement. Ce qu'elle montre vient de l'inventaire de Jarvis
(modules/maison/appareils/inventaire.py : Home Assistant + réseau local + bibliothèque des fiches).

  GET  /maison/etats      → {appareils, equipements, categories, synthese, bibliotheque, decouverts}  (tablette.py)
  POST /maison/commande   {entite, action, valeur?, service?, donnees?} → {ok, composant} ou {erreur}

Ce qui se pilote depuis la tablette, liste fermée : les actions du cockpit (PILOTAGE), les boutons des fiches de la
bibliothèque (vérifiés contre les fiches), les RÉGLAGES que Home Assistant déclare (entity_category = config). Les
volets, portails, serrures, alarme et scripts s'AFFICHENT seulement : actions critiques (voix et visage du
propriétaire, jamais à distance, CLAUDE.md), au PC. En mode tournage, tout passe par privacy.scrub_data.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from jarvis_core.modules.maison.appareils import bibliotheque as B
from jarvis_core.modules.maison.appareils import inventaire as I
from jarvis_core.modules.maison.home_assistant import registre as R

logger = logging.getLogger("jarvis.tablette.maison")

CRITIQUES = I.CRITIQUES
# domaine → actions du cockpit permises depuis la tablette (et le service Home Assistant de chacune)
PILOTAGE: dict[str, dict[str, str]] = {
    "light": {"basculer": "toggle", "luminosite": "turn_on"},
    "switch": {"basculer": "toggle"},
    "fan": {"basculer": "toggle"},
    "climate": {"consigne": "set_temperature"},
    "media_player": {"lecture": "media_play_pause", "plus": "volume_up", "moins": "volume_down", "basculer": "toggle"},
    "scene": {"activer": "turn_on"},
}
# domaine d'un réglage déclaré par Home Assistant → (service, clé de la valeur)
REGLAGES: dict[str, tuple[str, str]] = {
    "number": ("set_value", "value"), "select": ("select_option", "option"), "switch": ("toggle", ""),
    "input_boolean": ("toggle", ""), "input_number": ("set_value", "value"), "input_select": ("select_option", "option"),
}


def _ha() -> Any:
    from jarvis_core.modules.maison.home_assistant.homeassistant import HomeAssistantAdapter

    return HomeAssistantAdapter()


def _pilotable(c: dict[str, Any]) -> dict[str, Any]:
    if c:
        c["pilotable"] = c.get("domaine") in PILOTAGE
        c["reglable"] = c.get("categorie_ha") == "config" and c.get("domaine") in REGLAGES
    return c


# Les catégories du cockpit, dans l'ordre où elles s'affichent.
CATEGORIES: tuple[tuple[str, str], ...] = (
    ("multimedia", "Multimédia"), ("securite", "Sécurité"), ("eclairage", "Éclairage et prises"), ("climat", "Climat"),
    ("ouvrants", "Ouvrants"), ("electromenager", "Électroménager"), ("energie", "Énergie"), ("reseau", "Réseau"),
    ("informatique", "Informatique"), ("mobiles", "Mobiles"), ("capteurs", "Capteurs"),
)
# Les équipements d'une maison : présents s'ils sont dans Home Assistant (domaine, classe, nom), sinon « non détecté ».
EQUIPEMENTS: tuple[tuple[str, str, str, tuple[str, ...], tuple[str, ...], tuple[str, ...]], ...] = (
    # (clé, libellé, catégorie, domaines, classes, motifs de nom)
    ("alarme", "Alarme", "securite", ("alarm_control_panel",), (), ("alarme",)),
    ("intrusion", "Détection d'intrusion", "securite", (), ("motion", "occupancy", "presence"), ("mouvement", "intrusion")),
    ("cameras", "Caméras", "securite", ("camera",), (), ()),
    ("interphone", "Interphone / sonnette", "securite", (), ("doorbell",), ("interphone", "sonnette", "doorbell")),
    ("serrure", "Serrure connectée", "securite", ("lock",), (), ()),
    ("portes", "Portes et fenêtres", "ouvrants", (), ("door", "window", "opening"), ("porte",)),
    ("garage", "Porte de garage", "ouvrants", (), ("garage", "garage_door"), ("garage",)),
    ("portail", "Portail", "ouvrants", (), ("gate",), ("portail",)),
    ("volets", "Volets roulants", "ouvrants", (), ("shutter",), ("volet",)),
    ("stores", "Stores", "ouvrants", (), ("shade", "blind", "awning"), ("store",)),
    ("rideaux", "Rideaux", "ouvrants", (), ("curtain",), ("rideau",)),
    ("toit", "Fenêtre de toit", "ouvrants", (), (), ("velux", "toit")),
    ("lampes", "Lampes", "eclairage", ("light",), (), ()),
    ("prises", "Prises connectées", "eclairage", (), ("outlet",), ("prise",)),
    ("chauffage", "Chauffage", "climat", ("climate", "water_heater"), (), ("chauffage", "radiateur")),
    ("thermometres", "Températures", "climat", (), ("temperature",), ()),
    ("solaire", "Panneaux solaires", "energie", (), (), ("solaire", "solar", "photovolta", "pv ")),
    ("consommation", "Consommation électrique", "energie", (), ("power", "energy"), ()),
)


async def etats() -> dict[str, Any]:
    """L'inventaire de Jarvis, mis en forme pour le cockpit : catégories, équipements présents ou non, synthèse,
    bibliothèque (fiches détectées ou en réserve), appareils découverts par Home Assistant à raccorder."""
    from jarvis_core.socle.securite.privacy import scrub_data
    from jarvis_core.modules.satellites.android.tablette import DOSSIER

    inv = await I.inventaire()
    if inv.get("erreur"):
        return {"erreur": inv["erreur"], "appareils": []}
    appareils = inv["appareils"]
    for a in appareils:
        for c in a["composants"]:
            _pilotable(c)
        if a.get("photo") and not (DOSSIER / "appareils" / f"{a['photo']}.png").is_file():
            a["photo"] = ""                                   # la photo vit hors du dépôt : absente, le dessin la remplace
    tous = [c for a in appareils for c in a["composants"]]
    equipements = []
    for cle, libelle, cat, doms, classes, motifs in EQUIPEMENTS:
        trouves = [c for c in tous if c["domaine"] in doms or (classes and c["classe"] in classes)
                   or any(m in f" {c['nom'].lower()} " for m in motifs)]
        if cle == "consommation":
            trouves = [c for c in trouves if c["domaine"] == "sensor"]
        equipements.append({"cle": cle, "nom": libelle, "categorie": cat, "nombre": len(trouves),
                            "composants": [c["id"] for c in trouves][:40]})
    synthese = {"en_ligne": inv["machines"], "reseau": inv["machines"],
                "en_marche": sum(1 for a in appareils if a["en_marche"]), "appareils": len(appareils),
                "internet": next((c["etat"] == "on" for c in tous if "wan" in c["nom"].lower() and c["domaine"] == "binary_sensor"), None)}
    biblio = [f | {"detecte": sum(1 for a in appareils if (a.get("fiche") or {}).get("id") == f["id"])} for f in B.sommaire()]
    sortie = scrub_data({"heure": __import__("time").strftime("%H:%M:%S"), "appareils": appareils, "equipements": equipements,
                         "categories": [{"cle": k, "nom": n} for k, n in CATEGORIES], "synthese": synthese,
                         "bibliotheque": biblio, "decouverts": inv["decouverts"]})
    # L'identifiant d'un appareil (celui du registre de Home Assistant, 32 caractères hexadécimaux) n'est pas un secret,
    # mais le masquage le prenait pour un jeton : TOUS les appareils devenaient « •••••• », et toucher la CozyBox ouvrait
    # la fiche du convecteur (le premier de la liste au même identifiant). On les remet, dans le même ordre (5/11).
    for a, ident in zip(sortie.get("appareils", []), [x["id"] for x in appareils]):
        a["id"] = ident
    fiches = B.fiches()                                   # l'identifiant public d'un modèle 3D n'est pas un secret : le masquage
    for a in sortie.get("appareils", []):                 # (32 caractères hexadécimaux) le prendrait pour un jeton
        if a.get("fiche") and a["fiche"].get("id") in fiches:
            a["fiche"]["modele_3d"] = fiches[a["fiche"]["id"]].get("modele_3d", "")
    return sortie


def _bouton_de_fiche(dom: str, service: str, donnees: dict[str, Any]) -> bool:
    """Ce bouton existe-t-il, tel quel, dans une fiche de la bibliothèque (voie ha, non critique) ?"""
    from jarvis_core.modules.maison.appareils import bibliotheque as B

    return any(a.get("voie") == "ha" and a.get("domaine") == dom and a.get("service") == service and not a.get("critique")
               and (a.get("donnees") or {}) == donnees for f in B.fiches().values() for a in f.get("action", []))


async def commande(entite: str, action: str, valeur: Any = None, service: str = "",
                   donnees_fiche: dict[str, Any] | None = None) -> dict[str, Any]:
    """Une commande de la tablette, d'une liste fermée ; jamais un domaine critique. Soit une action du cockpit
    (PILOTAGE), soit un bouton d'une fiche de la bibliothèque (service + données, vérifiés contre les fiches)."""
    dom = entite.split(".", 1)[0]
    if dom in CRITIQUES:
        return {"erreur": "action critique : elle se fait au PC, avec ta voix et ton visage"}
    extra = dict(donnees_fiche or {})
    if action == "reglage":                              # un RÉGLAGE que Home Assistant déclare (entity_category = config)
        reg = await R.lire(_ha()) or {"entites": {}}
        if reg["entites"].get(entite, {}).get("categorie") != "config" or dom not in REGLAGES:
            return {"erreur": "ce n'est pas un réglage déclaré par Home Assistant"}
        service, cle = REGLAGES[dom]
        if cle:
            if valeur is None:
                return {"erreur": "valeur attendue"}
            extra = {cle: valeur}
    elif service:
        if not re.fullmatch(r"[a-z_]+", service) or not _bouton_de_fiche(dom, service, extra):
            return {"erreur": f"« {service} » n'est pas un bouton de fiche pour {dom}"}
    else:
        service = PILOTAGE.get(dom, {}).get(action) or ""
        extra = {}
    if not service:
        return {"erreur": f"« {action} » n'est pas permis sur {dom} depuis la tablette"}
    donnees: dict[str, Any] = {"entity_id": entite, **extra}
    try:
        if action == "luminosite":
            donnees["brightness_pct"] = max(1, min(100, int(valeur)))
        elif action == "consigne":
            donnees["temperature"] = max(5.0, min(30.0, round(float(valeur) * 2) / 2))
    except (TypeError, ValueError):
        return {"erreur": "valeur invalide"}
    ha = _ha()
    try:
        await ha._post_service(dom, service, donnees)                 # noqa: SLF001
    except Exception as exc:  # noqa: BLE001
        return {"erreur": str(exc)[:160]}
    logger.info("tablette · maison · %s → %s.%s", entite, dom, service)
    try:
        s = await asyncio.to_thread(ha._get, f"/api/states/{entite}")   # noqa: SLF001
        reg = await R.lire(ha) or {"entites": {}}
        return {"ok": True, "composant": _pilotable(I.composant(s, reg["entites"].get(entite, {}), "") or {})}
    except Exception:  # noqa: BLE001
        return {"ok": True}
