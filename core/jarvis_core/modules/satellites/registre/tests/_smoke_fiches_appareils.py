"""Test des fiches d'appareils (Paramètres › Appareils) : le vrai serveur des réglages, le vrai registre, les vraies fiches.

    cd core && .venv/bin/python -m jarvis_core.tests fiches_appareils

Tout est dans un dossier temporaire ; l'ADB est un petit script local ; aucun satellite n'est joint.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-fiches-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
os.environ["JARVIS_TABLETTE_DIR"] = str(TMP / "tablette")
ADB = TMP / "adb"
ADB.write_text("#!/bin/sh\necho 'List of devices attached'\necho 'ABC123 device product:x model:SM_X516B device:x'\n")
ADB.chmod(ADB.stat().st_mode | stat.S_IEXEC)
os.environ["JARVIS_ADB"] = str(ADB)

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def principal() -> None:
    from jarvis_core.socle.config import config
    from jarvis_core.surfaces import reglages_http as H
    from jarvis_core.modules.satellites.android import tablette as T
    from jarvis_core.modules.satellites.registre import fiches_appareils as F
    from jarvis_core.modules.satellites.registre.devices import DeviceRegistry
    from jarvis_core.modules.satellites.satellite_salon import salon_ingest
    from jarvis_core.modules.satellites.android.tablettes_tools import tablette
    from jarvis_core.modules.satellites.android.android_tools import android
    from jarvis_core.modules.satellites.registre.satellites_tools import TYPES
    from jarvis_core.modules.satellites.satellite_salon.satellite_tools import pieces, satellite
    from jarvis_core.modules.satellites.satellite_salon.pi_tools import pi

    caps_app = [{"name": c, "capability_id": c, "value": True} for c in ("audio.input", "audio.output", "display", "camera.capture")]
    reg = DeviceRegistry(fichier=TMP / "satellites.json")
    reg.register_local_core()
    reg.register("tablette-1", type="tablet", label="Tablette", metadata={"piece": "salon", "modele": "SM-X516B"})
    reg.update_capabilities("tablette-1", caps_app)
    reg.register("telephone-1", type="phone", label="Téléphone", metadata={"piece": "salon", "modele": "SM-N981B"})
    reg.update_capabilities("telephone-1", caps_app)
    reg.register("pi-chambre", type="raspberry_pi", label="Chambre", metadata={"piece": "chambre"})
    reg.update_capabilities("pi-chambre", [{"name": "audio.output", "capability_id": "audio.output", "value": True}])
    reg._devices["telephone-1"].online = False  # noqa: SLF001
    reg._devices["telephone-1"].last_seen = 1.0  # noqa: SLF001
    salon_ingest._Handler.devices = reg
    T._ecrire_appareils([{"id": "telephone-1", "nom": "Téléphone Samsung", "empreinte": "x", "fiche": {"genre": "téléphone", "modele": "SM-N981B"}},  # noqa: SLF001
                         {"id": "tablette-1", "nom": "Tablette Samsung", "empreinte": "y", "fiche": {"genre": "tablette", "modele": "SM-X516B"}},
                         {"id": "tablette-9", "nom": "Jamais inscrite", "empreinte": "z", "fiche": {"genre": "tablette"}}])  # noqa: SLF001

    srv = H.demarrer(0)
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def lire() -> dict:
        with urllib.request.urlopen(f"{base}/appareils", timeout=4) as r:
            return json.loads(r.read())

    def poster(chemin: str, corps: dict) -> tuple[int, dict]:
        rq = urllib.request.Request(base + chemin, json.dumps(corps).encode(), method="POST",
                                    headers={"Content-Type": "application/json", "X-Jarvis-Jeton": H.jeton()})
        try:
            with urllib.request.urlopen(rq, timeout=4) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    d = lire()
    par = {a["id"]: a for a in d["appareils"]}
    check("chaque appareil a sa fiche, séparée", {"tablette-1", "telephone-1", "pi-chambre", "nuc-main", "tablette-9"} <= set(par), str(list(par)))
    check("la tablette d'abord, le PC après les satellites", d["appareils"][0]["type"] == "tablet" and
          [a["type"] for a in d["appareils"]].index("nuc") > [a["type"] for a in d["appareils"]].index("raspberry_pi"))
    tab, tel, pichb = par["tablette-1"], par["telephone-1"], par["pi-chambre"]
    check("la fiche technique par le modèle annoncé : la tablette", tab["fiche"]["id"] == "samsung_galaxy_tab_s9_fe" and tab["fiche"]["certitude"] == "exacte")
    check("… et le téléphone", tel["fiche"]["id"] == "samsung_galaxy_note20_5g" and tel["fiche"]["certitude"] == "exacte")
    check("un Pi d'une autre pièce ne prend pas la fiche du Pi du salon", pichb["fiche"] is None)
    check("modèle inconnu : la fiche de sa famille, dite comme telle", par["tablette-9"]["fiche"]["certitude"] == "famille")

    pou = {p["libelle"]: p for p in tab["pouvoirs"]}
    check("une capacité annoncée rend le pouvoir possible", pou["L'écouter et lui répondre"]["disponible"])
    check("ADB : le modèle branché est reconnu malgré l'écriture d'adb", pou["Prendre une capture d'écran"]["disponible"])
    check("la caméra dit la vérité : pas encore utilisée", not pou["Voir par sa caméra"]["disponible"] and "micro" in pou["Voir par sa caméra"]["raison"])
    pt = {p["libelle"]: p for p in tel["pouvoirs"]}
    check("hors ligne : dit, avec sa raison", not pt["L'écouter et lui répondre"]["disponible"] and "hors ligne" in pt["L'écouter et lui répondre"]["raison"])
    check("l'état reste lisible hors ligne", pt["Lire son état"]["disponible"])
    check("pas branché en ADB : dit", "ADB" in pt["Prendre une capture d'écran"]["raison"])
    check("capacité non annoncée par un appareil en ligne : dite", "n'annonce pas" in pou["Ouvrir une de ses applications"]["raison"], pou["Ouvrir une de ses applications"]["raison"])
    check("le PC porte un nom, pas son identifiant", par["nuc-main"]["nom"] == "PC de Jarvis")
    from jarvis_core.socle.registre import modules as M
    check("le niveau vient du manifeste", {p["libelle"]: p for p in pichb["pouvoirs"]}["Lancer une commande"]["niveau"] == M.risque("pi"))
    M.basculer("android", False, source="test")
    coupe = {p["libelle"]: p for p in {a["id"]: a for a in lire()["appareils"]}["tablette-1"]["pouvoirs"]}
    check("module coupé : dit", "coupé" in coupe["Lire son état"]["raison"], coupe["Lire son état"]["raison"])
    M.basculer("android", True, source="test")

    # Chaque pouvoir pointe vers un outil et une action qui existent vraiment.
    outils = {"tablette": tablette, "android": android, "satellite": satellite, "pieces": pieces, "pi": pi}
    mauvais = [(p["outil"], p["action"]) for ps in F.POUVOIRS.values() for p in ps if p.get("outil")
               and p["action"] not in outils[p["outil"]].input_schema["properties"]["action"]["enum"]]
    check("chaque pouvoir vise une action réelle de son outil", not mauvais, str(mauvais))
    tous = {r.cle for r in config.reglages("appareils")}
    check("aucun réglage de la section oublié ni inventé", {c for v in F.REGLAGES.values() for c in v} == tous,
          str({c for v in F.REGLAGES.values() for c in v} ^ tous))
    brut = json.dumps(d)
    check("jamais d'adresse ni d'empreinte", '"host"' not in brut and "empreinte" not in brut and "192.168" not in brut)
    check("type téléphone nommé par l'outil satellites", TYPES["phone"] == "téléphone")

    # Nom et pièce, propres à un seul appareil.
    check("régler la pièce d'un appareil", poster("/appareils/telephone-1", {"piece": "  cuisine ", "nom": "Mon téléphone"})[0] == 200)
    par = {a["id"]: a for a in lire()["appareils"]}
    check("… seul lui change", par["telephone-1"]["piece"] == "cuisine" and par["telephone-1"]["nom"] == "Mon téléphone" and par["tablette-1"]["piece"] == "salon")
    check("un nom vide est refusé", poster("/appareils/telephone-1", {"nom": "  "})[0] == 400)
    check("un appareil inconnu est refusé", poster("/appareils/nimporte", {"nom": "x"})[0] == 400)
    check("le Pi ne se règle pas d'ici", poster("/appareils/pi-chambre", {"nom": "x"})[0] == 400 and not par["pi-chambre"]["modifiable"])

    # Ce que la page annonce remplace la supposition du départ ; rien d'autre n'est accepté.
    class Faux:
        id = "tablette-1"
    T._ETAT["devices"] = reg  # noqa: SLF001
    T._capacites_annoncees(Faux(), {"camera": False, "applis": True, "intrus": True, "micro": "oui"})  # noqa: SLF001
    caps = {c["capability_id"]: c["value"] for c in reg.get_capabilities("tablette-1")}
    check("la page annonce sa caméra absente", caps["camera.capture"] is False)
    check("une clé inconnue ou une valeur non booléenne est ignorée", "intrus" not in caps and caps["audio.input"] is True)
    srv.shutdown()


if __name__ == "__main__":
    principal()
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
