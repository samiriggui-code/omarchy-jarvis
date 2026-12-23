"""Smoke test — le check système : accès, flux complet, mise de côté, appareils reconnus, schéma. Sans réseau ; fichier jetable.

    python -m jarvis_core.tests controle
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.agents import roles  # noqa: E402
from jarvis_core.desktop.agent import DesktopAgent  # noqa: E402
from jarvis_core.modules.corps.soi import controle  # noqa: E402
from jarvis_core.modules.corps.soi.controle import etat, points, schema  # noqa: E402
from jarvis_core.modules.maison.reseau import decouverte  # noqa: E402
from jarvis_core.socle.securite import garde  # noqa: E402
from jarvis_core.socle.util import ui_hook  # noqa: E402

ECRAN: list[dict] = []
MAC = "AA:BB:CC:00:11:22"


def check(label: str, ok: object, detail: object = "") -> None:
    print(("  ✓ " if ok else "  ✗ ") + label)
    assert ok, (label, detail)


PONT: list[str] = []                                   # la cible du pont à chaque message montré


class Pont:
    cible = "tablette-9"


async def demander(arg: str) -> list[dict]:
    """Par le vrai point d'entrée : la commande venue de la page du PC."""
    ECRAN.clear()
    PONT.clear()
    agent = DesktopAgent.__new__(DesktopAgent)
    agent.bridge = Pont()
    ui_hook.emit = lambda m: (ECRAN.append(m), PONT.append(agent.bridge.cible))
    await agent.on_command(f"graphe controle {arg}".strip())
    for t in [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]:
        await t
    check("la réponse va au PC, et le tour de la tablette garde sa cible", agent.bridge.cible == "tablette-9" and set(PONT) <= {""}, PONT)
    return [m for m in ECRAN if str(m.get("kind", "")).startswith("controle")]


def faux_systemes() -> tuple[points.Systeme, ...]:
    def casse() -> points.Constat:
        raise OSError("capteur débranché")

    return (points.Systeme("MAC", "Machine", "support", "", (
        points.Point("MAC-1", "Bon", lambda: points.Constat("ok", "Tout va bien")),
        points.Point("MAC-2", "Cassé", casse),
        points.Point("LIE-1", "Alertes", lambda: points.Constat("crit", "Muet", q="Répare")))),
        points.Systeme("RES", "Réseau", "critique", "", (points.Point("RES-2", "Inconnus", points.inconnus),)))


async def scenario() -> None:
    points.systemes, points.erreurs = faux_systemes, lambda: [0.0] * 23 + [2.0]

    ms = await demander("")
    check("la roue reçoit d'abord ses systèmes, à la fin sa frise", ms[0]["phase"] == "debut" and ms[-1]["phase"] == "fin" and len(ms[-1]["erreurs"]) == 24)
    vus = {p["code"]: p for m in ms if m["phase"] == "points" for p in m["points"]}
    check("chaque point annoncé est rendu", set(vus) == {p["code"] for s in ms[0]["systemes"] for p in s["p"]}, vus)
    check("un contrôle qui plante est « non vérifié », jamais « bon »", vus["MAC-2"]["v"] == "rien")
    check("l'appareil sans nom est montré, celui qui en a un non", [a["nom"] for a in vus["RES-2"]["appareils"]] == ["Android_XYZ"], vus["RES-2"])
    check("aucune adresse ne part à l'écran", MAC not in json.dumps(ms) and "192.168." not in json.dumps(ms))

    p = (await demander("cote LIE-1"))[0]["points"][0]
    check("mis de côté : plus critique, et gardé sur disque", p["v"] == "pause" and etat.lire()["de_cote"] == ["LIE-1"], p)
    check("remis dans la roue : de nouveau critique", (await demander("cote LIE-1"))[0]["points"][0]["v"] == "crit")
    cle = vus["RES-2"]["appareils"][0]["cle"]
    check("« c'est à moi » : l'appareil n'est plus inconnu", (await demander(f"reconnu {cle}"))[0]["points"][0]["v"] == "ok")
    check("le fichier ne contient pas l'adresse matérielle", MAC not in etat.FICHIER.read_text())
    check("un code inventé ne fait rien", await demander("refaire ZZZ-9") == [])

    c = (await demander("chemin LIE-1"))[0]
    ids = {b["id"] for b in c["boites"]}
    check("le chemin de la panne montre un maillon cassé, entre des boîtes qui existent",
          any(x["casse"] for x in c["liens"]) and all({x["de"], x["vers"]} <= ids for x in c["liens"]), c)
    schema.dessiner = lambda code, nom, constat, **k: f"<svg>{code} {k['theme']}</svg>"
    check("le schéma est rendu pour le thème demandé", (await demander("schema LIE-1 light"))[0]["svg"] == "<svg>LIE-1 light</svg>")

    garde.fixer_origine(garde.DISTANT)
    check("un clic sur l'écran du PC marche même si la dernière phrase venait de loin", (await demander("refaire MAC-1"))[0]["phase"] == "points")
    check("mais un tour venu de loin n'a pas le check", bool(controle.acces_refuse()))
    garde.fixer_origine(garde.VOIX)
    roles.role_courant = lambda: "enfant"
    ms = await demander("")
    check("un enfant n'a ni la roue ni les points", len(ms) == 1 and ms[0]["phase"] == "refus" and "systemes" not in ms[0], ms)


def main() -> None:
    etat.FICHIER = Path(tempfile.mkdtemp()) / "controle.json"
    roles.role_courant = lambda: roles.PROPRIETAIRE
    garde.fixer_origine(garde.VOIX)
    decouverte.machines = lambda: [{"nom": "Télé du salon", "mac": "AA:BB:CC:00:11:33", "ips": ["192.0.2.5"], "fabricant": "Sony"},
                                   {"nom": "Android_XYZ", "mac": MAC, "ips": ["192.0.2.6"], "fabricant": ""}]

    asyncio.run(scenario())

    ici = [0.0] * 24
    h = points._par_heure([(int(time.time()), 3.0), (int(time.time()) - 25 * 3600, 9.0)], max)  # noqa: SLF001
    ici[23] = 3.0
    check("la frise range la dernière heure à la fin et oublie la veille d'avant", h == ici, h)
    print("tout est vert")


if __name__ == "__main__":
    main()
