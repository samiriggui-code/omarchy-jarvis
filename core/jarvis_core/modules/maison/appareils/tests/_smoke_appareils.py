"""Test de l'inventaire de la maison (module Appareils) par son vrai point d'entrée, `inventaire()`, et des commandes
de la tablette (`tablette_maison.commande`) — Home Assistant, son registre et le réseau sont simulés, rien ne sort.

    cd core && .venv/bin/python -m jarvis_core.tests appareils

Adresses : la plage de documentation 192.0.2.0/24 (RFC 5737), aucune adresse réelle.
Ce qu'il prouve : les liens sont EXACTS (adresse matérielle, identifiant mDNS, IP d'un capteur, entité suivie), deux
appareils semblables ne se mélangent pas, une machine à plusieurs cartes reste UNE machine, une IP périmée ne relie
rien, la fiche de la bibliothèque est choisie par ses preuves et ses boutons reliés aux entités ; la tablette n'appelle
que des services de fiche, des réglages déclarés par Home Assistant, jamais un domaine critique.
"""
from __future__ import annotations

import asyncio
import sys
import time

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def etat(eid: str, st: str, nom: str, **attr: object) -> dict:
    return {"entity_id": eid, "state": st, "attributes": {"friendly_name": nom, **attr}}


ETATS = [
    etat("media_player.chambre", "paused", "Chambre", app_name="YouTube"),
    etat("remote.chambre", "on", "Chambre"),
    etat("binary_sensor.apple_tv_chambre", "on", "Apple TV Chambre", device_class="connectivity"),
    etat("binary_sensor.ipad_1", "off", "iPad 1", device_class="connectivity"),
    etat("binary_sensor.ipad_2", "off", "iPad 2", device_class="connectivity"),
    etat("sensor.temps_ecran_ipad_1", "1.5", "Temps d'écran iPad 1", device_class="duration"),
    etat("sensor.temps_ecran_ipad_b", "0.5", "Temps d'écran iPad B", device_class="duration"),
    etat("sensor.hp_ilo_sante", "OK", "HP ILO santé"),
    etat("binary_sensor.nuc", "off", "NUC", device_class="connectivity"),
    etat("select.lave_linge_programme", "coton", "Lave-linge programme", options=["coton", "eco"]),
    etat("sensor.lave_linge_etat", "stop", "Lave-linge état", device_class="enum"),
    etat("lock.porte", "locked", "Porte d'entrée"),
    etat("switch.ecran_salon", "off", "Écran salon"),
    etat("switch.ecran_salon_muet", "off", "Écran salon muet"),
]
REGISTRE = {
    "appareils": {
        "5a1e0c2b9d8f47e6a3b1c0d9e8f7a6b5": {"id": "5a1e0c2b9d8f47e6a3b1c0d9e8f7a6b5", "nom": "Chambre", "modele": "Apple TV 4K", "modele_id": "", "fabricant": "Apple", "zone": "chambre",
                    "logiciel": "26.0", "materiel": "", "service": False, "macs": ["F2:9A:10:00:00:01"], "integrations": ["apple_tv"],
                    "etat_integrations": ["loaded"], "lien": ""},
        "dev_ll": {"id": "dev_ll", "nom": "Lave-linge", "modele": "", "modele_id": "", "fabricant": "", "zone": "", "logiciel": "",
                   "materiel": "", "service": False, "macs": [], "integrations": ["smartthings"], "etat_integrations": ["loaded"], "lien": ""},
        "7c3d2e1f0a9b48c7d6e5f4a3b2c1d0e9": {"id": "7c3d2e1f0a9b48c7d6e5f4a3b2c1d0e9", "nom": "Porte", "modele": "", "modele_id": "", "fabricant": "", "zone": "", "logiciel": "",
                      "materiel": "", "service": False, "macs": [], "integrations": ["zha"], "etat_integrations": ["loaded"], "lien": ""},
    },
    "entites": {
        "media_player.chambre": {"appareil": "5a1e0c2b9d8f47e6a3b1c0d9e8f7a6b5", "integration": "apple_tv", "categorie": "", "zone": ""},
        "remote.chambre": {"appareil": "5a1e0c2b9d8f47e6a3b1c0d9e8f7a6b5", "integration": "apple_tv", "categorie": "", "zone": ""},
        "binary_sensor.apple_tv_chambre": {"integration": "command_line"},
        "binary_sensor.ipad_1": {"integration": "command_line"}, "binary_sensor.ipad_2": {"integration": "command_line"},
        "sensor.temps_ecran_ipad_1": {"integration": "history_stats"}, "sensor.temps_ecran_ipad_b": {"integration": "history_stats"},
        "sensor.hp_ilo_sante": {"integration": "hp_ilo"}, "binary_sensor.nuc": {"integration": "command_line"},
        "select.lave_linge_programme": {"appareil": "dev_ll", "integration": "smartthings", "categorie": "config"},
        "sensor.lave_linge_etat": {"appareil": "dev_ll", "integration": "smartthings", "categorie": ""},
        "lock.porte": {"appareil": "7c3d2e1f0a9b48c7d6e5f4a3b2c1d0e9", "integration": "zha", "categorie": ""},
        "switch.ecran_salon": {"integration": "command_line"}, "switch.ecran_salon_muet": {"integration": "command_line"},
    },
    "zones": {"chambre": {"nom": "Chambre", "etage": "Étage"}},
    "integrations": {}, "decouverts": [{"integration": "dlna_dms", "technologie": "DLNA", "nom": "Box", "source": "ssdp"}],
    "liens": {"ip": {"appletvchambre": "192.0.2.172", "ipad1": "192.0.2.11", "ipad2": "192.0.2.84", "nuc": "192.0.2.37"},
              "suit": {"tempsdecranipad1": "binary_sensor.ipad_1", "tempsdecranipadb": "binary_sensor.ipad_2"},
              "ilo": ["sensor.hp_ilo_"],
              "paquet": {"ecransalon": "jarvis_ecran_salon", "ecransalonmuet": "jarvis_ecran_salon"}},
}


def machine(ips: list[str], macs: list[str], nom: str, **k: object) -> dict:
    return {"nom": nom, "type": "capteur", "fabricant": k.get("fabricant", ""), "en_ligne": True, "ip": ips[0], "ips": ips, "mac": macs[0],
            "macs": macs, "connexion": "", "bande": "", "signal": None, "debit_rx": None, "debit_tx": None, "vu": int(time.time()),
            "type_box": "", "mdns_services": set(k.get("services", ())), "mdns_modeles": set(k.get("modeles", ())),
            "mdns_ids": set(k.get("ids", ()))}


MACHINES = [
    machine(["192.0.2.172"], ["40:CB:C0:00:00:01"], "Chambre", modeles=["AppleTV6,2"], ids=["F2:9A:10:00:00:01"], services=["_airplay._tcp"]),
    machine(["192.0.2.11"], ["D2:00:00:00:00:11"], "iPad A"),
    machine(["192.0.2.84"], ["BA:00:00:00:00:84"], "iPad B"),
    machine(["192.0.2.43", "192.0.2.44", "192.0.2.57"], ["94:18:82:00:00:6E", "94:18:82:00:00:6C", "94:18:82:00:00:6D"], "serveur"),
    machine(["192.0.2.188"], ["94:65:9C:00:00:B9"], "jarvis"),
    machine(["192.0.2.45"], ["EA:00:00:00:00:45"], "Appareil inconnu"),     # rien d'annoncé, adresse aléatoire
]
BAUX = {"192.0.2.37": "94:65:9C:00:00:B9"}       # bail PÉRIMÉ : cette machine répond ailleurs (.188) — et D.baux() l'exclut


class FauxHA:
    configured = True
    url, token = "http://ha.invalid", "x"
    appels: list[tuple[str, str, dict]] = []

    def _get(self, chemin: str) -> object:
        if chemin == "/api/states":
            return ETATS
        return next(s for s in ETATS if chemin.endswith(s["entity_id"]))

    async def _post_service(self, dom: str, service: str, donnees: dict) -> None:
        FauxHA.appels.append((dom, service, donnees))


async def principal() -> None:
    import jarvis_core.modules.maison.home_assistant.homeassistant as H
    from jarvis_core.modules.satellites.android import tablette_maison as T
    from jarvis_core.modules.maison.appareils import bibliotheque as B
    from jarvis_core.modules.maison.appareils import inventaire as I
    from jarvis_core.modules.maison.home_assistant import registre as R
    from jarvis_core.modules.maison.reseau import decouverte as D

    async def lire(ha: object = None) -> dict:
        return REGISTRE
    H.HomeAssistantAdapter = FauxHA                      # type: ignore[misc]
    R.lire = lire                                         # type: ignore[assignment]
    B.les_miens, B.declaree = lambda: [], lambda nom: None   # type: ignore[assignment]  # pas les fichiers du propriétaire
    R.ip_ilo = lambda: "192.0.2.43"                        # type: ignore[assignment]
    D.machines = lambda: MACHINES                         # type: ignore[assignment]
    D.baux = lambda: {}                                   # le vrai baux() écarte les machines présentes (voir decouverte)

    print("1. La bibliothèque")
    f = B.fiches()
    check("des fiches se lisent", len(f) >= 1 and "apple_tv_4k_2017" in f, str(len(f)))
    i = B.identifier({"mdns_modeles": {"AppleTV6,2"}})
    check("le modèle annoncé en mDNS suffit (certitude exacte)", bool(i) and i["fiche"]["id"] == "apple_tv_4k_2017" and i["certitude"] == "exacte")
    check("sans preuve, pas de fiche précise", (B.identifier({}) or {"fiche": {"generique": True}})["fiche"].get("generique", False))
    # le chauffage Sauter : la box et le radiateur ont CHACUN leur fiche (la box n'est plus un « interrupteur » qui
    # allumait… le mode absence ; le radiateur n'a plus les préréglages éco/absent qu'il n'a pas)
    from jarvis_core.modules.maison.appareils import inventaire as INV
    clim = {"domaine": "climate", "etat": "heat", "actuelle": 17.03, "consigne": 15.5}
    check("un convecteur se lit par sa température et sa consigne",
          INV.mesure_climat([clim]) == "17,0 °C · consigne 15,5 °C", INV.mesure_climat([clim]))
    syr = B.fiches()["sauter_cozytouch"]
    check("le convecteur du salon a la photo du 1500 W, les autres celle du 1000 W",
          syr.get("photo_piece", {}).get("Salon") == "sauter_syrtis_1500" and syr.get("photo") == "sauter_syrtis_1000")
    check("arrêté, il le dit", INV.mesure_climat([clim | {"etat": "off"}]) == "17,0 °C · arrêté")
    check("un appareil sans chauffage n'a pas de mesure", INV.mesure_climat([{"domaine": "light", "etat": "on"}]) == "")
    box = B.identifier({"ha_modeles": {"Hub IO Sauter"}, "ha_integrations": {"cozytouch"}, "ha_fabricants": {"Atlantic"}})
    piece = B.identifier({"ha_modeles": {"Room (Salon)"}, "ha_integrations": {"cozytouch"}, "ha_fabricants": {"Atlantic"}})
    check("la CozyBox Sauter a sa fiche de passerelle", bool(box) and box["fiche"]["id"] == "sauter_cozybox", str(box and box["fiche"]["id"]))
    check("le radiateur Sauter a sa fiche, avec programme et boost, sans éco ni absent",
          bool(piece) and piece["fiche"]["id"] == "sauter_cozytouch"
          and {"programme", "boost"} <= {x["cle"] for x in piece["fiche"]["action"]}
          and not {"eco", "absent"} & {x["cle"] for x in piece["fiche"]["action"]}, str(piece and piece["fiche"]["id"]))
    deux = [{"id": "button.nas_redemarrer", "nom": "NAS Redémarrer", "domaine": "button", "etat": "unknown", "categorie_ha": "config"},
            {"id": "button.nas_eteindre", "nom": "NAS Éteindre", "domaine": "button", "etat": "unknown", "categorie_ha": "config"}]
    fiche = {"id": "t", "action": [{"cle": "r", "libelle": "Redémarrer", "voie": "ha", "domaine": "button", "service": "press", "entite": ["redemarr"]},
                                   {"cle": "x", "libelle": "Sans motif", "voie": "ha", "domaine": "button", "service": "press"}]}
    acts = {x["cle"]: x for x in B.resoudre(fiche, deux, "NAS")["actions"]}
    check("le motif de la fiche vise LA bonne entité (Redémarrer, pas Éteindre)", acts["r"].get("entite") == "button.nas_redemarrer")
    check("sans motif, deux boutons possibles : le bouton reste inactif", not acts["x"]["disponible"])
    selects = [{"id": "select.ll", "nom": "Lave-linge", "domaine": "select", "etat": "stop", "options": ["stop", "run", "pause"]},
               {"id": "select.ll_essorage", "nom": "Lave-linge essorage", "domaine": "select", "etat": "1400", "options": ["400", "1400"]}]
    run = B.resoudre({"id": "l", "action": [{"cle": "d", "libelle": "Démarrer", "voie": "ha", "domaine": "select",
                                             "service": "select_option", "donnees": {"option": "run"}}]}, selects, "LL")["actions"][0]
    check("un select_option ne vise que le select qui propose l'option", run.get("entite") == "select.ll")

    print("2. L'inventaire, par son vrai point d'entrée")
    t0 = time.monotonic()
    inv = await I.inventaire()
    check("rapide", time.monotonic() - t0 < 5)
    par_nom = {a["nom"]: a for a in inv["appareils"]}
    atv = par_nom.get("Chambre")
    check("Apple TV : UNE entrée (registre HA + capteur de présence + machine mDNS)",
          atv is not None and {c["id"] for c in atv["composants"]} >= {"media_player.chambre", "binary_sensor.apple_tv_chambre"}
          and sum(1 for a in inv["appareils"] if a.get("reseau", {}).get("ip") == "192.0.2.172") == 1, str(sorted(par_nom)))
    check("Apple TV : sa fiche, par preuve exacte", bool(atv) and (atv.get("fiche") or {}).get("id") == "apple_tv_4k_2017"
          and atv["fiche"]["certitude"] == "exacte")
    allumer = next((x for x in (atv or {}).get("fiche", {}).get("actions", []) if x["cle"] == "allumer"), {})
    check("un bouton de fiche est relié à SON entité", allumer.get("disponible") and allumer.get("entite") == "media_player.chambre", str(allumer))
    check("Apple TV : pièce et étage du registre", bool(atv) and atv["piece"] == "Chambre" and atv["etage"] == "Étage")
    i1, i2 = par_nom.get("iPad 1"), par_nom.get("iPad 2")
    check("deux iPad, deux entrées", bool(i1) and bool(i2))
    check("le temps d'écran suit SON iPad (history_stats)", bool(i1 and i2)
          and "sensor.temps_ecran_ipad_1" in {c["id"] for c in i1["composants"]}
          and "sensor.temps_ecran_ipad_b" in {c["id"] for c in i2["composants"]})
    check("iPad : connecté d'après le balayage (le ping de HA échoue)", bool(i1) and i1["etat"] == "en ligne" and i1["en_marche"])
    serveurs = [a for a in inv["appareils"] if set((a.get("reseau") or {}).get("ips", [])) & {"192.0.2.43", "192.0.2.57"}]
    check("trois cartes, une machine, avec ses capteurs iLO", len(serveurs) == 1 and len(serveurs[0]["reseau"]["ips"]) == 3
          and "sensor.hp_ilo_sante" in {c["id"] for c in serveurs[0]["composants"]})
    nuc = par_nom.get("NUC")
    check("une IP sans machine : déconnecté, jamais rattaché au PC", bool(nuc) and nuc["etat"] == "déconnecté" and not nuc.get("reseau")
          and "binary_sensor.nuc" not in {c["id"] for a in inv["appareils"] if a["nom"] == "jarvis" for c in a["composants"]})
    check("la technologie de contrôle est dite", bool(atv) and {"apple_tv", "command_line"} <= {t["integration"] for t in atv["technologies"]})
    inconnu = next((a for a in inv["appareils"] if (a.get("reseau") or {}).get("ip") == "192.0.2.45"), {})
    check("une machine sans aucune preuve : aucune fiche (pas « capteur de température »), rangée dans Réseau",
          bool(inconnu) and inconnu.get("fiche") is None and inconnu["categorie"] == "reseau" and inconnu["type"] == "inconnu", str(inconnu.get("fiche")))
    ecran = par_nom.get("Écran salon") or {}
    f = ecran.get("fiche") or {}
    check("le paquet de Jarvis désigne exactement sa fiche (écran Samsung MDC)", f.get("id") == "samsung_ecran_mdc" and f.get("certitude") == "exacte", str(f.get("id")))
    alim = next((x for x in f.get("actions", []) if x["cle"] == "alimentation"), {})
    check("« =switch.ecran_salon » : l'allumage vise CET interrupteur, pas celui de la sourdine", alim.get("entite") == "switch.ecran_salon", str(alim))
    check("les découvertes de HA remontent", inv["decouverts"] and inv["decouverts"][0]["integration"] == "dlna_dms")

    print("3. Les commandes de la tablette")
    FauxHA.appels.clear()
    r = await T.commande("media_player.chambre", "fiche", service="turn_on", donnees_fiche={})
    check("un bouton de fiche passe", r.get("ok") and FauxHA.appels[-1][:2] == ("media_player", "turn_on"), str(r))
    r = await T.commande("media_player.chambre", "fiche", service="play_media", donnees_fiche={"media_content_id": "x"})
    check("un service absent des fiches est refusé", "erreur" in r and len(FauxHA.appels) == 1, str(r))
    r = await T.commande("remote.chambre", "fiche", service="send_command", donnees_fiche={"command": "rm -rf"})
    check("des données absentes des fiches sont refusées", "erreur" in r, str(r))
    r = await T.commande("lock.porte", "fiche", service="unlock")
    check("un domaine critique est refusé", "erreur" in r and "critique" in r["erreur"], str(r))
    r = await T.commande("select.lave_linge_programme", "reglage", "eco")
    check("un réglage déclaré par HA (config) passe", r.get("ok") and FauxHA.appels[-1] == ("select", "select_option",
          {"entity_id": "select.lave_linge_programme", "option": "eco"}), str(r))
    r = await T.commande("sensor.lave_linge_etat", "reglage", "run")
    check("ce qui n'est pas un réglage de HA est refusé", "erreur" in r, str(r))

    print("4. L'affichage de la tablette")
    e = await T.etats()
    check("le cockpit lit l'inventaire", len(e["appareils"]) == len(inv["appareils"]) and e["synthese"]["reseau"] == len(MACHINES))
    ids = [a["id"] for a in e["appareils"]]
    check("chaque appareil garde SON identifiant (jamais masqué en « •••••• ») : toucher l'un n'ouvre pas l'autre",
          ids == [a["id"] for a in inv["appareils"]] and len(set(ids)) == len(ids) and not any("•" in i for i in ids), str(ids[:4]))
    check("la bibliothèque est fournie, avec ce qui est détecté",
          any(f["id"] == "apple_tv_4k_2017" and f["detecte"] == 1 for f in e["bibliotheque"]))
    reglable = next((c for a in e["appareils"] for c in a["composants"] if c["id"] == "select.lave_linge_programme"), {})
    check("un réglage de HA est marqué réglable, avec ses options", reglable.get("reglable") and reglable.get("options") == ["coton", "eco"])


def main() -> int:
    asyncio.run(principal())
    print("\nTout est bon." if not FAILS else f"\nÉCHECS : {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
