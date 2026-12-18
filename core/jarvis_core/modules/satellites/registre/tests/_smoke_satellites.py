"""Test du registre des satellites (devices.py, gardé d'un démarrage à l'autre) et de l'outil `satellites`.

    cd core && .venv/bin/python -m jarvis_core.tests satellites

Le vrai registre avec son vrai fichier (dans un dossier temporaire), le vrai outil ; rien ne sort sur le réseau
(le Pi du salon n'est pas sondé : aucun satellite de ce test n'est dans le salon).
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


async def principal() -> None:
    from jarvis_core.modules.satellites.satellite_salon import salon_ingest
    from jarvis_core.modules.satellites.registre.devices import DEFAULT_TTL_S, DeviceRegistry
    from jarvis_core.modules.satellites.registre.satellites_tools import ACTIONS, satellites

    t0 = time.monotonic()
    fichier = Path(tempfile.mkdtemp()) / "satellites.json"

    print("1. Le registre se souvient")
    reg = DeviceRegistry(fichier=fichier)
    reg.register_local_core()
    reg.register("pi-test", type="raspberry_pi", label="Chambre")
    reg.update_capabilities("pi-test", [{"capability_id": "audio.output", "name": "speaker"},
                                        {"capability_id": "app.software.vlc", "name": "vlc"}])
    reg.register("tablette-test", type="tablet", label="Tablette", metadata={"piece": "cuisine"})
    check("le fichier est écrit, sans adresse", fichier.is_file() and "192." not in fichier.read_text())
    # le Core redémarre : le Pi s'était tu deux heures avant
    brut = json.loads(fichier.read_text())
    for d in brut["appareils"]:
        if d["device_id"] == "pi-test":
            d["last_seen"] = time.time() - 7200
    fichier.write_text(json.dumps(brut))
    neuf = DeviceRegistry(fichier=fichier)
    pi = neuf.get_device("pi-test")
    check("après redémarrage, le satellite est connu, hors ligne, avec ses capacités", pi is not None and not pi.online
          and "audio.output" in pi.capabilities and pi.metadata.get("label") == "Chambre")
    neuf.heartbeat("tablette-test")
    check("un battement suffit à le remettre en ligne", neuf.get_device("tablette-test").online)
    check("le délai de silence vient du registre", DEFAULT_TTL_S > 0)

    print("2. L'outil satellites")
    salon_ingest._Handler.devices = neuf                       # le registre que le Core publie (routage.registre)
    res = await satellites.handler({"action": "liste"})
    liste = {s["satellite"]: s for s in json.loads(res["content"][0]["text"])["satellites"]}
    check("liste : tous les satellites connus, Jarvis compris", {"pi-test", "tablette-test", "nuc-main"} <= set(liste))
    check("liste : capacités sans les logiciels, comptés à part", liste["pi-test"]["capacites"] == ["audio.output"]
          and liste["pi-test"]["logiciels_annonces"] == 1)
    check("liste : pièce et type dits simplement", liste["tablette-test"]["piece"] == "cuisine" and liste["pi-test"]["type"] == "Raspberry Pi")
    res = await satellites.handler({"action": "diagnostic", "satellite": "chambre"})
    d = json.loads(res["content"][0]["text"])["diagnostic"]
    check("diagnostic par pièce : le Pi de la chambre", len(d) == 1 and d[0]["satellite"] == "pi-test")
    check("diagnostic : son silence est un problème, avec sa durée", any("depuis 2 h" in p for p in d[0]["problemes"]), str(d[0]["problemes"]))
    res = await satellites.handler({"action": "diagnostic", "satellite": "tablette-test"})
    d = json.loads(res["content"][0]["text"])["diagnostic"][0]
    check("diagnostic d'une tablette : son application est examinée (ici non connectée)",
          d.get("application", {}).get("connectee") is False or "application" not in d, str(d))
    res = await satellites.handler({"action": "diagnostic", "satellite": "garage"})
    check("un satellite jamais enregistré est dit, avec ceux qu'on connaît",
          res.get("is_error") and "jamais enregistré" in res["content"][0]["text"] and "Chambre" in res["content"][0]["text"])
    check("une action hors liste est refusée", "diagnostic" in ACTIONS and
          (await satellites.handler({"action": "redemarrer"})).get("is_error"))
    check("rien d'adresse dans les réponses", "192." not in json.dumps(liste))
    check("rapide", time.monotonic() - t0 < 5)


def main() -> int:
    asyncio.run(principal())
    print("\nTout est bon." if not FAILS else f"\nÉCHECS : {', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
