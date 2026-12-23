"""L'INVENTAIRE de la maison (module Appareils) : une entrée par appareil réel, avec sa fiche.

Trois sources, chacune à sa place, réunies ici par des PREUVES EXACTES (jamais par ressemblance de noms) :

  1. Home Assistant (modules/maison/home_assistant/registre.py) DÉCLARE les appareils, leurs entités, la technologie
     qui contrôle chacune, ses réglages : c'est lui qui détecte et rend pilotable.
  2. La découverte (modules/maison/reseau/decouverte.py) dit ce qui est CONNECTÉ maintenant, une machine par carte mère,
     et ce qu'elle annonce (mDNS : modèle exact, identifiants).
  3. La bibliothèque (bibliotheque.py, fiches/) dit CE QU'EST l'appareil et ce qu'on peut en faire.

Les preuves qui relient : adresse matérielle (registre de HA ↔ machine), identifiant annoncé en mDNS, IP d'un capteur
de présence des paquets de Jarvis, entité suivie par un history_stats, préfixe des capteurs de l'iLO ; enfin, une
même fiche PRÉCISE pour un appareil vu seulement par le nuage et une machine du réseau, seuls de leur sorte.

  await inventaire() → {"appareils": [...], "machines": int, "decouverts": [...]} ou {"erreur": …}
"""
from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any

from jarvis_core.modules.maison.appareils import bibliotheque as B
from jarvis_core.modules.maison.home_assistant import registre as R
from jarvis_core.modules.maison.reseau import decouverte as D

logger = logging.getLogger("jarvis.appareils.inventaire")

# Ce qu'on lit de Home Assistant. Pas de device_tracker ni de person : la présence de la famille n'est pas un appareil.
VUS = ("light", "switch", "fan", "climate", "media_player", "cover", "lock", "alarm_control_panel", "scene", "script",
       "camera", "vacuum", "input_boolean", "water_heater", "binary_sensor", "sensor", "update", "weather", "button",
       "select", "number", "remote")
# Actions critiques (CLAUDE.md : voix ET visage du propriétaire, jamais à distance)
CRITIQUES = ("cover", "lock", "alarm_control_panel", "script")
# Ce qui n'est pas un appareil de la maison : les sessions Plex des lecteurs (les « services » de HA sont écartés par
# le registre lui-même, entry_type = service).
_PAS_APPAREIL = ("Plex (",)
# Type d'un appareil sans fiche (pour son dessin) ← motifs sur le nom, le modèle et le fabricant
TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("lave_linge", ("lave-linge", "washer", "lave linge")), ("apple_tv", ("apple tv",)),
    ("box", ("player pop", "freebox player", "android tv")),
    ("routeur", ("freebox server", "freebox v", "routeur", "répéteur", "repeteur", "wi-fi")),
    ("imprimante", ("officejet", "printer", "imprimante")),
    ("serveur", ("media server", "proliant", "ilo", "nuc", "desktop", "serveur", "hp mini")),
    ("tv", ("tv ", " tv", "bravia", "téléviseur", "television", "tizen", "écran ", "ecran ")),
    ("tablette", ("ipad", "tablette", "galaxy tab")), ("telephone", ("galaxy a", "iphone", "téléphone", "phone")),
)
CATEGORIE_DU_TYPE = {"tv": "multimedia", "box": "multimedia", "apple_tv": "multimedia", "routeur": "reseau",
                     "serveur": "informatique", "imprimante": "informatique", "lave_linge": "electromenager",
                     "lumiere": "eclairage", "prise": "eclairage", "camera": "securite", "serrure": "securite",
                     "thermostat": "climat", "ventilateur": "climat", "volet": "ouvrants", "tablette": "mobiles",
                     "telephone": "mobiles", "capteur": "capteurs"}
# type deviné (sans fiche) → les familles de fiches où chercher la sienne
FAMILLES_DU_TYPE = {"serveur": ("serveur", "ordinateur", "portable", "nas"), "routeur": ("routeur", "repeteur", "passerelle"),
                    "prise": ("prise", "interrupteur"), "lumiere": ("lumiere",), "capteur": ("capteur", "detecteur")}
# famille d'une fiche → le dessin de l'interface
DESSIN = {"repeteur": "routeur", "passerelle": "routeur", "ordinateur": "serveur", "portable": "serveur", "nas": "serveur"}
EN_MARCHE = ("on", "playing", "paused", "idle", "run", "running", "heat", "auto", "home", "recording", "streaming")


def _plier(t: str) -> str:
    from jarvis_core.socle.util.texte import cle_alnum

    return cle_alnum(str(t))


def _prefixe(nom: str) -> str:
    """« Écran salon muet » → « Écran salon » : les deux premiers mots (trois si le deuxième est court)."""
    mots = nom.split(" — ")[0].strip().split()
    n = 3 if len(mots) > 3 and len(mots[1]) <= 3 else 2
    return " ".join(mots[:n]) if len(mots) > n else " ".join(mots)


def type_de(nom: str, modele: str, fabricant: str, domaines: set[str]) -> str:
    t = f" {nom} {modele} {fabricant} ".lower()
    for genre, motifs in TYPES:
        if any(m in t for m in motifs):
            return genre
    for dom, genre in (("camera", "camera"), ("climate", "thermostat"), ("light", "lumiere"), ("media_player", "tv"),
                       ("cover", "volet"), ("lock", "serrure"), ("switch", "prise"), ("fan", "ventilateur")):
        if dom in domaines:
            return genre
    return "capteur"


def composant(s: dict[str, Any], ent: dict[str, Any], piece: str) -> dict[str, Any] | None:
    """Une entité de Home Assistant, telle que l'inventaire la montre (avec sa technologie et sa catégorie)."""
    eid = str(s.get("entity_id") or "")
    dom = eid.split(".", 1)[0]
    if dom not in VUS or s.get("state") == "unavailable" or ent.get("cache") or ent.get("coupe"):
        return None
    a = s.get("attributes") or {}
    c: dict[str, Any] = {"id": eid, "nom": str(a.get("friendly_name") or eid), "domaine": dom, "etat": str(s.get("state")),
                         "classe": str(a.get("device_class") or ""), "icone": str(a.get("icon") or ""), "piece": piece,
                         "critique": dom in CRITIQUES, "integration": ent.get("integration", ""),
                         "categorie_ha": ent.get("categorie", "")}
    if a.get("unit_of_measurement"):
        c["unite"] = str(a["unit_of_measurement"])
    if dom == "light" and a.get("brightness") is not None:
        c["luminosite"] = round(int(a["brightness"]) * 100 / 255)
    if dom == "climate":
        c.update(consigne=a.get("temperature"), actuelle=a.get("current_temperature"),
                 mini=a.get("min_temp", 7), maxi=a.get("max_temp", 30))
    if dom == "media_player":
        c.update(titre=a.get("media_title") or "", appli=a.get("app_name") or a.get("source") or "",
                 volume=round(float(a["volume_level"]) * 100) if a.get("volume_level") is not None else None,
                 sources=list(a.get("source_list") or [])[:40])
    if dom in ("select", "input_select"):
        c["options"] = [str(o) for o in a.get("options") or []][:60]
    if dom in ("number", "input_number"):
        c.update(mini=a.get("min"), maxi=a.get("max"), pas=a.get("step"))
    return c


def _degres(v: Any) -> str:
    try:
        return f"{float(v):.1f}".replace(".", ",") + " °C"
    except (TypeError, ValueError):
        return ""


def mesure_climat(composants: list[dict[str, Any]]) -> str:
    """Ce qui compte pour un convecteur, un radiateur ou un thermostat : « 17,0 °C · consigne 15,5 °C » (la température
    de la pièce, puis la consigne ; « arrêté » s'il ne chauffe pas). Vide pour tout autre appareil."""
    c = next((c for c in composants if c["domaine"] == "climate"), None)
    if c is None:
        return ""
    actuelle, consigne = _degres(c.get("actuelle")), _degres(c.get("consigne"))
    if c.get("etat") == "off":
        return " · ".join(x for x in (actuelle, "arrêté") if x)
    return " · ".join(x for x in (actuelle, f"consigne {consigne}" if consigne else "") if x)


def etat_principal(cs: list[dict[str, Any]]) -> tuple[str, bool]:
    """(ce qu'on lit sur la carte, en marche ?) : le lecteur, sinon la connectivité, l'alimentation, l'état de la machine."""
    def cherche(f: Any) -> dict[str, Any] | None:
        return next((c for c in cs if f(c)), None)
    c = (cherche(lambda c: c["domaine"] == "media_player")
         or cherche(lambda c: c["domaine"] == "binary_sensor" and c["classe"] == "connectivity")
         or cherche(lambda c: c["domaine"] == "switch" and any(m in c["nom"].lower() for m in ("alimentation", "power")))
         or cherche(lambda c: c["domaine"] == "sensor" and c["classe"] == "enum")
         or cherche(lambda c: c["domaine"] in ("climate", "light", "switch", "camera"))
         or (cs[0] if cs else None))
    if c is None:
        return "—", False
    return c["etat"], c["etat"] in EN_MARCHE


def _nouveau(cle: str, nom: str, piece: str, etage: str, d: dict[str, Any] | None = None) -> dict[str, Any]:
    d = d or {}
    return {"id": cle, "nom": nom, "piece": piece or "Maison", "etage": etage, "modele": d.get("modele", ""),
            "fabricant": d.get("fabricant", ""), "logiciel": d.get("logiciel", ""), "composants": [],
            "macs": set(d.get("macs", ())), "ips": set(), "integrations": set(d.get("integrations", ())), "paquets": set(),
            "etat_integrations": set(d.get("etat_integrations", ())), "machine": None, "ha": bool(d)}


def _reunir(dst: dict[str, Any], src: dict[str, Any]) -> None:
    """src rejoint dst (même machine prouvée). Le nom d'un vrai appareil de Home Assistant prime sur un capteur seul."""
    if src["ha"] and not dst["ha"]:
        for k in ("id", "nom", "piece", "etage", "modele", "fabricant", "logiciel"):
            dst[k] = src[k] or dst[k]
        dst["ha"] = True
    dst["composants"].extend(src["composants"])
    for k in ("macs", "ips", "integrations", "etat_integrations", "paquets"):
        dst[k] |= src[k]
    for k in ("modele", "fabricant", "logiciel"):
        dst[k] = dst[k] or src[k]
    if dst["piece"] == "Maison" and src["piece"] != "Maison":
        dst["piece"], dst["etage"] = src["piece"], src["etage"] or dst["etage"]


def _preuves(a: dict[str, Any]) -> dict[str, Any]:
    m = a.get("machine") or {}
    return {"mdns_modeles": set(m.get("mdns_modeles", ())), "mdns_services": set(m.get("mdns_services", ())),
            "ha_modeles": [a["modele"]] if a["modele"] and a["ha"] else [], "ha_fabricants": [a["fabricant"]] if a["ha"] and a["fabricant"] else [],
            "ha_integrations": set(a["integrations"]), "macs": list(a["macs"] | set(m.get("macs", ()))),
            "fabricant_reseau": m.get("fabricant", ""), "nom_reseau": f"{m.get('nom', '')} {a['nom']}",
            "type_reseau": m.get("type_box", ""), "paquets": set(a["paquets"])}


def _camera_usb(motif: str) -> bool:
    """Une caméra de ce nom est-elle branchée au PC ? (noms que Linux donne aux caméras, sans rien ouvrir)"""
    try:
        return any(motif.lower() in p.name.lower() for p in Path("/dev/v4l/by-id").iterdir())
    except OSError:
        return False


def _declarer(appareils: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les appareils que le propriétaire a déclarés (`B.les_miens`) : celui qu'on voit déjà prend son nom, sa pièce et sa fiche ; les autres
    sont rendus à part, présents ou absents. Reconnus par un nom EXACT, jamais par ressemblance."""
    absents = []
    for i, m in enumerate(B.les_miens()):
        f = B.fiches().get(str(m.get("fiche") or ""))
        ident = {"fiche": f, "points": 100, "preuves": ["référence donnée par le propriétaire"], "certitude": "exacte"} if f else None
        noms = {_plier(str(x)) for x in (m.get("reseau") if isinstance(m.get("reseau"), list) else [])} - {""}
        a = next((a for a in appareils if noms & {_plier(a["nom"]), _plier(str((a.get("machine") or {}).get("nom") or ""))}), None)
        if a is None:
            a = _nouveau(f"mien:{i}", "", "", "")
            a["present"] = bool(m.get("usb")) and _camera_usb(str(m["usb"]))
            absents.append(a)
        a["nom"], a["_id"] = str(m["nom"]).strip(), ident or a.get("_id")
        if m.get("piece"):
            a["piece"] = str(m["piece"])
    return absents


async def inventaire() -> dict[str, Any]:
    from jarvis_core.modules.maison.home_assistant.homeassistant import HomeAssistantAdapter

    ha = HomeAssistantAdapter()
    if not ha.configured:
        return {"erreur": "Home Assistant n'est pas raccordé", "appareils": []}
    try:
        brut = await asyncio.to_thread(ha._get, "/api/states")        # noqa: SLF001 — la seule voie vers les états
    except Exception as exc:  # noqa: BLE001
        return {"erreur": f"Home Assistant ne répond pas ({type(exc).__name__})", "appareils": []}
    reg = await R.lire(ha) or {"appareils": {}, "entites": {}, "zones": {}, "decouverts": [], "liens": R.liens_paquets()}
    liens = reg["liens"]
    ilo = await asyncio.to_thread(R.ip_ilo)
    machines = await asyncio.to_thread(D.machines)

    # 1. les entités, rangées par appareil de Home Assistant ; celles sans appareil, par ce qui les relie
    groupes: dict[str, dict[str, Any]] = {}
    sans: list[tuple[dict[str, Any], str]] = []
    for s in brut if isinstance(brut, list) else []:
        eid = str(s.get("entity_id") or "")
        ent = reg["entites"].get(eid, {})
        d = reg["appareils"].get(ent.get("appareil", ""))
        zone = reg["zones"].get(ent.get("zone") or (d or {}).get("zone", ""), {})
        if (c := composant(s, ent, zone.get("nom") or "Maison")) is None:
            continue
        if d is not None and (d["service"] or any(d["nom"].startswith(x) for x in _PAS_APPAREIL)):
            continue
        if d is None:
            sans.append((c, zone.get("etage", "")))
            continue
        groupes.setdefault(d["id"], _nouveau(d["id"], d["nom"], zone.get("nom", ""), zone.get("etage", ""), d))["composants"].append(c)
    du_composant = {c["id"]: k for k, g in groupes.items() for c in g["composants"]}

    def paquet_de(c: dict[str, Any]) -> str:
        return liens.get("paquet", {}).get(_plier(c["nom"])) or next(
            (v for k, v in liens.get("paquet", {}).items() if k.startswith("ilo:") and c["id"].startswith(k[4:])), "")
    attente = []
    for c, etage in sans:
        n = _plier(c["nom"])
        ip = liens["ip"].get(n) or (ilo if ilo and any(c["id"].startswith(p) for p in liens["ilo"]) else "")
        if ip:
            cle = f"ip:{ip}"
            g = groupes.setdefault(cle, _nouveau(cle, c["nom"] if liens["ip"].get(n) else _prefixe(c["nom"]), c["piece"], etage))
            g["ips"].add(ip)
            g["composants"].append(c)
            if pq := paquet_de(c):
                g["paquets"].add(pq)
            du_composant[c["id"]] = cle
        else:
            attente.append((c, etage))
    for c, etage in attente:
        suivie = liens["suit"].get(_plier(c["nom"]))
        if suivie and suivie in du_composant:                    # « Temps d'écran iPad 1 » → l'appareil de binary_sensor.ipad_1
            groupes[du_composant[suivie]]["composants"].append(c)
            continue
        cle = f"~{_prefixe(c['nom'])}"                            # même paquet, même début de nom : « Écran salon … »
        g = groupes.setdefault(cle, _nouveau(cle, _prefixe(c["nom"]), c["piece"], etage))
        g["composants"].append(c)
        if pq := paquet_de(c):
            g["paquets"].add(pq)

    # 2. les fiches d'une même machine : même adresse matérielle (celle d'une IP éteinte vient du bail de la box), ou
    #    deux appareils de Home Assistant de même nom (une intégration par service : androidtv, androidtv_remote, cast)
    baux = D.baux()
    for g in groupes.values():
        g["macs"].update(baux[ip] for ip in g["ips"] if ip in baux)
    liste: list[dict[str, Any]] = []
    for g in sorted(groupes.values(), key=lambda g: not g["ha"]):
        if g["modele"] and re.search(r"\d+\.\d+\.\d+\.\d+", g["nom"]):       # « Android TV freebox-player.local » → le modèle
            g["nom"] = g["modele"].split(" (")[0]
        cles = {D.meme_machine(m) for m in g["macs"]}
        cible = next((r for r in liste if cles & {D.meme_machine(m) for m in r["macs"]}
                      or (g["ha"] and r["ha"] and _plier(r["nom"]) == _plier(g["nom"]))), None)
        if cible is not None:
            _reunir(cible, g)
        else:
            liste.append(g)

    # 3. chaque fiche retrouve sa machine sur le réseau, par preuve exacte ; une machine = un appareil
    par_cle = {D.meme_machine(m): h for h in machines for m in h["macs"]}
    par_id = {D.meme_machine(i): h for h in machines for i in h.get("mdns_ids", ())}
    par_ip = {ip: h for h in machines for ip in h["ips"]}
    a_machine: dict[int, dict[str, Any]] = {}
    appareils: list[dict[str, Any]] = []
    for g in liste:
        h = (next((par_cle[k] for m in g["macs"] if (k := D.meme_machine(m)) in par_cle), None)
             or next((par_id[k] for m in g["macs"] if (k := D.meme_machine(m)) in par_id), None)
             or next((par_ip[ip] for ip in g["ips"] if ip in par_ip), None))
        if h is not None and id(h) in a_machine:
            _reunir(a_machine[id(h)], g)
            continue
        g["machine"] = h
        if h is not None:
            a_machine[id(h)] = g
        appareils.append(g)
    for h in machines:
        if id(h) not in a_machine:
            g = _nouveau(f"lan:{h['mac']}", h["nom"], "Réseau", "")
            g["fabricant"], g["machine"] = h["fabricant"], h
            a_machine[id(h)] = g
            appareils.append(g)

    # 4. la fiche de chaque appareil ; un appareil vu seulement par le nuage (SmartThings…) et une machine du réseau
    #    qui ont la MÊME fiche précise, seuls de leur sorte, sont le même appareil
    def ident(a: dict[str, Any]) -> dict[str, Any] | None:
        donnee = B.declaree(str((a.get("machine") or {}).get("nom") or ""))
        if donnee:
            return donnee
        if not a["composants"] and not a["ha"]:
            # une machine vue seulement sur le réseau : AUCUNE famille devinée (elle tombait en « capteur » et recevait la
            # fiche du capteur de température) ; seules ses preuves (fabricant de la carte, nom, mDNS) la désignent
            return B.identifier(_preuves(a), "")
        t = type_de(a["nom"], a["modele"], a["fabricant"], {c["domaine"] for c in a["composants"]})
        return B.identifier(_preuves(a), FAMILLES_DU_TYPE.get(t, (t,)))
    for a in appareils:
        a["_id"] = ident(a)
    miens = _declarer(appareils)

    def precise(a: dict[str, Any]) -> str:
        i = a["_id"]
        return i["fiche"]["id"] if i and not i["fiche"].get("generique") else ""
    nuage = [a for a in appareils if a["ha"] and a["machine"] is None and not a["macs"] and not a["ips"] and precise(a)]
    reseau_seul = [a for a in appareils if not a["ha"] and a["machine"] is not None and precise(a)]
    for a in nuage:
        memes = [r for r in reseau_seul if precise(r) == precise(a)]
        if len(memes) == 1 and sum(1 for x in nuage if precise(x) == precise(a)) == 1:
            r = memes[0]
            r_machine = r["machine"]
            _reunir(a, r | {"ha": False})
            a["machine"] = r_machine
            appareils.remove(r)
            reseau_seul.remove(r)
            a["_id"] = ident(a)

    # le même appareil vu deux fois : un paquet de Jarvis sans adresse (l'écran MDC) et son capteur de présence, dont la
    # machine a annoncé le MÊME modèle exact. Preuve exacte des deux côtés, sinon on ne réunit rien.
    exacts = [a for a in appareils if a["_id"] and a["_id"]["certitude"] == "exacte" and precise(a)]
    for a in [x for x in exacts if x["machine"] is None and not x["macs"] and not x["ips"]]:
        memes = [r for r in exacts if r is not a and r["machine"] is not None and precise(r) == precise(a)]
        if len(memes) == 1:
            r = memes[0]
            r_machine = r["machine"]
            _reunir(a, r | {"ha": False})
            a["machine"] = r_machine
            appareils.remove(r)
            a["_id"] = ident(a)

    appareils += miens
    ordre = {d: i for i, d in enumerate(VUS)}
    sortie = []
    for a in appareils:
        a["composants"].sort(key=lambda c: (ordre[c["domaine"]], c["nom"].lower()))
        h, idf = a.pop("machine"), a.pop("_id")
        fiche = idf["fiche"] if idf else None
        doms = {c["domaine"] for c in a["composants"]}
        seul_reseau = not a["composants"] and not a["ha"]
        famille = (fiche or {}).get("famille") or ("inconnu" if seul_reseau else type_de(a["nom"], a["modele"], a["fabricant"], doms))
        a["type"] = DESSIN.get(famille, famille)
        a["categorie"] = (fiche or {}).get("categorie") or ("reseau" if seul_reseau else CATEGORIE_DU_TYPE.get(a["type"], "capteurs"))
        a["etat"], a["en_marche"] = etat_principal(a["composants"])
        a["mesure"] = mesure_climat(a["composants"])
        connu = bool(a["macs"] or a["ips"])
        if h is not None:
            a["reseau"] = {k: h[k] for k in ("nom", "type", "fabricant", "en_ligne", "ip", "ips", "mac", "macs", "connexion",
                                             "bande", "signal", "debit_rx", "debit_tx", "vu")}
            if a["etat"] in ("off", "—", "unknown") and doms <= {"binary_sensor", "sensor", "remote", "update"}:
                a["etat"], a["en_marche"] = "en ligne", True          # ce que dit le balayage prime sur un ping qui échoue
        elif connu and (a["etat"] in ("off", "unknown", "—") or all(c["classe"] == "connectivity" for c in a["composants"])):
            a["etat"], a["en_marche"] = "déconnecté", False
        if "present" in a:                                       # déclaré par le propriétaire, que rien d'autre ne montre
            a["etat"], a["en_marche"] = ("branché", True) if a.pop("present") else ("absent en ce moment", False)
        a["critique"] = any(c["critique"] for c in a["composants"])
        # la technologie qui contrôle l'appareil : ses intégrations Home Assistant, et celle de chaque entité seule
        techno = sorted(a["integrations"] | {c["integration"] for c in a["composants"] if c.get("integration")})
        a["technologies"] = [{"integration": t, "libelle": R.technologie(t)} for t in techno]
        a["integration_en_echec"] = bool(a["etat_integrations"] - {"loaded"})
        a["fiche"] = None
        if fiche:
            a["fiche"] = B.resoudre(fiche, a["composants"], a["nom"]) | {"certitude": idf["certitude"], "preuves": idf["preuves"]}
            a["modele"] = a["modele"] or (fiche.get("nom", "") if not fiche.get("generique") else "")
            a["fabricant"] = a["fabricant"] or fiche.get("fabricant", "")
            # une fiche commune à plusieurs appareils peut donner une photo par pièce (le convecteur 1500 W du salon,
            # les 1000 W des chambres) : `[photo_piece] Salon = "…"`, sinon sa photo
            a["photo"] = (fiche.get("photo_piece") or {}).get(a.get("piece", ""), "") or fiche.get("photo", "")
        for k in ("macs", "ips", "integrations", "etat_integrations", "paquets", "ha"):
            a.pop(k, None)
        sortie.append(a)
    sortie.sort(key=lambda g: (g["piece"] in ("Maison", "Réseau"), g["piece"] == "Réseau", not g["en_marche"],
                               g["type"] == "capteur", g["nom"].lower()))
    return {"appareils": sortie, "machines": len(machines), "decouverts": reg.get("decouverts", [])}
