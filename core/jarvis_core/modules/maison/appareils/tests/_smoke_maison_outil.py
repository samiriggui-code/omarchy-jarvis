"""L'outil `maison` : la vraie fonction, les vrais accords ; le cockpit et ses commandes sont simulés, rien n'est piloté.

    cd core && .venv/bin/python -m jarvis_core.tests maison_outil
"""
from __future__ import annotations

import asyncio
import json
import sys

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


ETATS = {"synthese": {"en_marche": 2, "reseau": 3}, "categories": [{"cle": "climat", "nom": "Climat"}, {"cle": "multimedia", "nom": "Multimédia"}],
         "decouverts": [], "appareils": [
    {"id": "c1", "nom": "Convecteur chambre filles", "piece": "Chambre filles", "categorie": "climat", "etat": "heat", "modele": "Room", "mesure": "19 °C",
     "reseau": {"en_ligne": True, "ip": "192.0.2.9", "mac": "AA:BB", "nom": "Prenom-Secret"},
     "composants": [{"id": "climate.filles", "nom": "Pièce", "domaine": "climate", "etat": "heat", "pilotable": True, "consigne": 20, "actuelle": 19},
                    {"id": "switch.boost", "nom": "Boost", "domaine": "switch", "etat": "off", "pilotable": True},
                    {"id": "sensor.t", "nom": "Température", "domaine": "sensor", "etat": "19", "unite": "°C"}],
     "fiche": {"nom": "Sauter Cozytouch", "certitude": "forte", "niveau": "pilotable", "note": "n", "caracteristiques": {"Marque": "Sauter"}, "actions": [
         {"cle": "c20", "libelle": "Consigne 20 °C", "groupe": "G", "voie": "ha", "disponible": True, "entite": "climate.filles", "service": "set_temperature", "donnees": {"temperature": 20}},
         {"cle": "stop", "libelle": "Arrêter le chauffage", "groupe": "G", "voie": "ha", "disponible": True, "confirmer": True, "entite": "climate.filles", "service": "turn_off", "donnees": {}},
         {"cle": "conso", "libelle": "Consommation", "groupe": "G", "voie": "jarvis", "disponible": True, "demande": "combien consomme le convecteur ?"},
         {"cle": "mur", "libelle": "Sur l'appareil", "groupe": "G", "voie": "appareil", "disponible": False, "raison": "se fait sur l'appareil lui-même"}]}},
    {"id": "c2", "nom": "Convecteur salon", "piece": "Salon", "categorie": "climat", "etat": "heat", "modele": "Room", "composants": [], "fiche": {}},
    {"id": "t1", "nom": "TV Sony", "piece": "Maison", "categorie": "multimedia", "etat": "on", "modele": "KDL", "composants": [], "fiche": {"nom": "KDL", "generique": False, "actions": []}},
]}


async def principal() -> None:
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.maison.appareils import maison_tools as O
    from jarvis_core.modules.satellites.android import tablette_maison as T

    envois: list[tuple] = []

    async def etats() -> dict:
        return ETATS

    async def commande(*a: object) -> dict:
        envois.append(a)
        return {"erreur": "action critique"} if a[0] == "lock.porte" else {"ok": True}
    T.etats, T.commande = etats, commande
    ecran: list[dict] = []
    ui_hook.emit = ecran.append
    ui_hook.etat_interface = {"maison": {"ouvert": False}}

    async def poser(**a: object) -> tuple[str, bool]:
        r = await O.maison.handler(a)
        return r["content"][0]["text"], bool(r.get("is_error"))
    t, e = await poser(action="lire")
    check("lire : les appareils par catégorie, leur modèle", not e and "Climat :" in t and "Convecteur salon" in t and "KDL" in t, t)
    t, _ = await poser(action="lire", categorie="multimedia")
    check("lire : une catégorie", "TV Sony" in t and "Convecteur" not in t)
    t, e = await poser(action="fiche", appareil="convecteur chambre filles")
    d = json.loads(t)
    check("fiche : boutons, commandes, mesures, fiche technique", not e and {b["cle"] for b in d["boutons"]} == {"c20", "stop", "conso", "mur"} and d["commandes"] and d["mesures"] and d["fiche_technique"])
    check("jamais d'adresse ni de nom réseau", "192.0.2" not in t and "AA:BB" not in t and "Prenom" not in t, t)
    t, e = await poser(action="fiche", appareil="convecteur")
    check("plusieurs possibles : dit, sans choisir", e and "plusieurs" in t and "salon" in t)
    t, e = await poser(action="fiche", appareil="filles convecteur")
    check("nom et pièce dans le désordre", not e)
    t, e = await poser(action="fiche", appareil="grille-pain")
    check("inconnu : dit", e and "aucun appareil" in t)

    ecran.clear()
    t, e = await poser(action="aller", appareil="TV Sony", onglet="fiche")
    cmds = [x for x in ecran if x.get("kind") == "maison_cmd" or x.get("t") == "ui_cmd"]
    check("aller : l'interface s'ouvre et la commande part", not e and bool(cmds), str(ecran))
    texte = json.dumps(ecran, ensure_ascii=False)
    check("aller : l'appareil et l'onglet sont dans la commande", '"appareil"' in texte and '"t1"' in texte and '"fiche"' in texte, texte)
    for args, attendu in (({"categorie": "climat"}, '"climat"'), ({"piece": "salon"}, '"Salon"'), ({"bibliotheque": True}, "bibliotheque")):
        ecran.clear()
        await poser(action="aller", **args)
        check(f"aller {list(args)[0]}", attendu in json.dumps(ecran, ensure_ascii=False))
    t, e = await poser(action="aller", categorie="martien")
    check("catégorie inconnue : dite", e and "Climat" in t)
    t, _ = await poser(action="etat")
    check("etat : fermé", "fermé" in t)
    t, e = await poser(action="defiler")
    check("défiler sans cockpit ouvert : dit", e)
    ui_hook.etat_interface = {"maison": {"ouvert": True, "rubrique": "climat", "appareil": "TV Sony"}}
    t, _ = await poser(action="etat")
    check("etat : ce qui est affiché", "TV Sony" in t)
    ecran.clear()
    t, e = await poser(action="defiler", sens="fin")
    check("défiler", not e and '"fin"' in json.dumps(ecran))

    envois.clear()
    t, e = await poser(action="agir", appareil="filles", bouton="c20")
    check("agir : un bouton sans confirmation part", not e and envois and envois[-1][0] == "climate.filles" and envois[-1][3] == "set_temperature", str(envois))
    envois.clear()
    t, e = await poser(action="agir", appareil="filles", bouton="stop")
    check("agir : à confirmer, rien ne part sans accord", e and not envois, t)
    owner_gate.heard("oui vas-y")
    t, e = await poser(action="agir", appareil="filles", bouton="stop")
    check("après le oui du propriétaire, il part", not e and envois and envois[-1][3] == "turn_off", t)
    envois.clear()
    t, e = await poser(action="agir", appareil="filles", bouton="conso")
    check("un bouton « par Jarvis » rend la demande, sans commande", not e and "combien consomme" in t and not envois)
    t, e = await poser(action="agir", appareil="filles", bouton="mur")
    check("indisponible : la raison est dite", e and "sur l'appareil" in t and not envois)
    t, e = await poser(action="agir", appareil="filles", composant="Pièce", commande="consigne", valeur=19)
    check("commande directe : consigne", not e and envois[-1][:3] == ("climate.filles", "consigne", 19), str(envois))
    envois.clear()
    t, e = await poser(action="agir", appareil="filles", composant="Boost", commande="basculer")
    check("basculer demande l'accord", e and not envois)
    O._child = lambda: True
    t, e = await poser(action="agir", appareil="filles", bouton="c20")
    check("un enfant ne pilote pas", e and "enfant" in t and not envois)
    t, e = await poser(action="lire")
    check("un enfant peut lire", not e)
    O._child = lambda: False
    t, e = await poser(action="n_importe")
    check("liste fermée d'actions", e)

    from jarvis_core.modules.corps.soi import presentation as P
    from jarvis_core.modules.corps.soi.parametres_tools import parametres

    check("présentation : une transition anglaise par étape", len(P.TOUR) == len(P.TOUR_EN), f"{len(P.TOUR)} / {len(P.TOUR_EN)}")
    scenes = [q for i, q in P.TOUR if i.startswith(("Entrons dans la maison", "Mes réglages aussi"))]
    check("présentation : les deux chapitres sont là", len(scenes) == 2)
    check("présentation : la scène Maison ne pilote rien et finit fermée", "action agir (tu ne pilotes RIEN" in scenes[0] and "maison action fermer" in scenes[0])
    check("présentation : la scène Paramètres ne change rien et finit fermée", "action regler, regler_appareil" in scenes[1] and "parametres action fermer" in scenes[1])
    enum = O.maison.input_schema["properties"]["action"]["enum"]
    check("présentation : les actions citées existent", all(f"maison action {x}" in scenes[0] or x not in ("aller", "fiche", "defiler", "retour", "fermer") for x in enum)
          and {"aller", "appareils", "defiler", "fermer"} <= set(parametres.input_schema["properties"]["action"]["enum"]))


if __name__ == "__main__":
    asyncio.run(principal())
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
