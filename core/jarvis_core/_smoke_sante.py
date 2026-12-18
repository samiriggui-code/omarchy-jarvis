"""Santé du ProDesk et rapport du soir (14/10) : ce qui remonte sur le téléphone, et seulement les changements.

Capteurs, disques et services remplacés par des doublures ; ntfy remplacé par une liste. Aucun appel réseau.

    cd core && .venv/bin/python -m jarvis_core._smoke_sante
"""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    os.environ["JARVIS_EVENEMENTS_REPOS"] = "0"
    from jarvis_core.brain import evenements, rapport, sante as S

    evenements.JOURNAL = Path(tempfile.mkdtemp(prefix="smoke-sante-")) / "evenements.jsonl"   # jamais le vrai journal

    publies: list = []
    evenements.abonner(lambda ev: publies.append(ev))
    mesures = {"temp": 60.0, "mem": 40.0, "disque": 30.0}
    services = {"jarvis-interface": True, "jarvis-whatsapp": True, "autark": False, "tailscaled": True, "sshd": True,
                "jarvis-artifacts": True, "jarvis-mdns": True}
    S.temperature = lambda: mesures["temp"]
    S.memoire_disponible_pct = lambda: mesures["mem"]
    S.disques = lambda: {"/": mesures["disque"]}
    S.service_actif = lambda nom, utilisateur: services.get(nom)

    def tour() -> list:
        n = len(publies)
        s.verifier()
        return publies[n:]

    print("1. Tout va bien : rien ne part")
    s = S.Sante()
    check("premier contrôle : rien", tour() == [])
    check("deuxième contrôle : rien", tour() == [])

    print("2. Température")
    mesures["temp"] = 95.0
    check("un pic isolé ne déclenche rien", tour() == [])
    evs = tour()
    check("deux contrôles au-dessus du seuil : une alerte p4", len(evs) == 1 and evs[0].priorite == 4
          and "95" in evs[0].texte and evs[0].source == "prodesk", str([e.texte for e in evs]))
    check("toujours chaud : pas de répétition", tour() == [])
    mesures["temp"] = 85.0
    check("sous le seuil mais pas assez redescendu : rien", tour() == [])
    mesures["temp"] = 70.0
    evs = tour()
    check("retour à la normale annoncé, aussi au téléphone", len(evs) == 1 and evs[0].priorite == 3
          and evs[0].donnees.get("telephone") is True)

    print("3. Disque et mémoire")
    mesures["disque"] = 98.0
    evs = tour()
    check("disque plein à 98 % : alerte p5 tout de suite", len(evs) == 1 and evs[0].priorite == 5)
    mesures["disque"] = 50.0
    check("disque libéré : retour", len(tour()) == 1)
    mesures["mem"] = 2.0
    tour()
    evs = tour()
    check("mémoire presque pleine deux fois : alerte", len(evs) == 1 and evs[0].type == "memoire")
    mesures["mem"] = 40.0
    tour()

    print("4. Services")
    services["jarvis-whatsapp"] = False
    tour()
    evs = tour()
    check("service tombé : une question « je le relance ? »", len(evs) == 1 and evs[0].donnees.get("question") is True
          and "jarvis-whatsapp" in evs[0].texte and evs[0].priorite == 4, str([e.texte for e in evs]))
    services["autark"] = None
    check("un service arrêté dès le départ n'est pas surveillé", tour() == [])
    services["jarvis-whatsapp"] = True
    evs = tour()
    check("service reparti : annoncé", len(evs) == 1 and evs[0].type == "service_ok")
    check("le résumé du soir dit l'état", "ProDesk" in s.resume() and "tout va bien" in s.resume() and "°C" in s.resume(),
          s.resume())

    print("5. Le veilleur : alerte au téléphone, avec ou sans quelqu'un devant le PC")
    from jarvis_core.modules.communication.messages import ntfy_tools
    from jarvis_core.desktop.proactive import Proactive

    envois: list = []
    ntfy_tools.disponible = lambda: True
    ntfy_tools.envoyer = lambda titre, message, **kw: envois.append((titre, message, kw)) or (True, "envoyé")

    class Agent:
        dit: list = []

        async def announce(self, texte):
            self.dit.append(texte)

    p = Proactive(Agent())
    ev = evenements.Evenement("prodesk", "service_arrete", "Le service x s'est arrêté. Je le relance ?", 4,
                              donnees={"question": True})
    asyncio.run(p._sur_evenement(ev))
    check("présent devant le PC : l'alerte part quand même sur le téléphone",
          len(envois) == 1 and envois[0][2].get("question") is True and envois[0][2].get("priorite") == 4)
    check("et elle est dite à la maison", Agent.dit and "relance" in Agent.dit[-1])
    os.environ["JARVIS_NTFY_ALERTES"] = "absent"
    asyncio.run(p._sur_evenement(ev))
    check("JARVIS_NTFY_ALERTES=absent : présent → pas de téléphone", len(envois) == 1)
    os.environ.pop("JARVIS_NTFY_ALERTES")
    asyncio.run(p._sur_evenement(evenements.Evenement("reseau", "info", "Une info.", 3)))
    check("une simple info (p3) ne part pas sur le téléphone", len(envois) == 1)

    print("6. Le rapport du soir : rédigé, gardé, pas envoyé")
    with tempfile.TemporaryDirectory() as d:
        rapport.ETAT, rapport.DOSSIER = Path(d) / "rapport-soir.txt", Path(d) / "rapports"
        soir, matin = datetime(2026, 10, 14, 20, 5), datetime(2026, 10, 14, 19, 59)
        check("avant 20:00 : pas encore", not rapport.a_rediger(matin))
        check("après 20:00 : à rédiger", rapport.a_rediger(soir))
        rapport.marquer_redige(soir)
        check("une seule fois par jour", not rapport.a_rediger(soir))
        check("le lendemain : de nouveau", rapport.a_rediger(datetime(2026, 10, 15, 20, 1)))
        os.environ["JARVIS_RAPPORT_SOIR"] = "0"
        check("JARVIS_RAPPORT_SOIR=0 le coupe", not rapport.a_rediger(datetime(2026, 10, 15, 23, 0)))
        os.environ["JARVIS_RAPPORT_SOIR"] = "21:30"
        check("l'heure se règle", not rapport.a_rediger(datetime(2026, 10, 15, 21, 0))
              and rapport.a_rediger(datetime(2026, 10, 15, 21, 31)))
        os.environ.pop("JARVIS_RAPPORT_SOIR")
        rapport._projets = lambda: [{"projet": "ichivol", "integres": 3, "total": 5, "agents": 0}]
        rapport._ipads = lambda: {"iPad A": 320, "iPad B": 45}
        from jarvis_core.modules.memoire.memoire import notes_tools

        coffre = Path(d) / "coffre"
        coffre.mkdir()
        notes_tools._vault = lambda: coffre
        n = len(envois)
        r, envoye = rapport.rediger_et_garder(s)
        check("le rapport est gardé (données)", rapport.lire(r["date"]) is not None and rapport.lire()["date"] == r["date"])
        check("et en note Obsidian", (coffre / "Jarvis" / "Rapports" / f"{r['date']}.md").is_file())
        check("il ne part PAS sur le téléphone (choix du propriétaire)", not envoye and len(envois) == n)
        os.environ["JARVIS_RAPPORT_TELEPHONE"] = "1"
        _, envoye = rapport.rediger_et_garder(s)
        check("JARVIS_RAPPORT_TELEPHONE=1 : il y part aussi", envoye and len(envois) == n + 1)
        os.environ.pop("JARVIS_RAPPORT_TELEPHONE")
        t = rapport.texte(r)
        check("le texte reprend la journée, le ProDesk, les iPads et les projets",
              "alerte" in t and "ProDesk" in t and "iPad A 5 h 20" in t and "ichivol 3/5" in t, t)
        check("la courbe de température du jour est gardée", isinstance(r["prodesk"].get("courbe"), dict) and r["prodesk"]["courbe"])

        print("7. Le brief de la journée (outil journee) : fenêtres")
        from jarvis_core.modules.corps.soi import journee_tools as J
        from jarvis_core.modules.corps.interface.display_tools import _prepare

        r["prodesk"]["courbe"] = {"9": 70, "10": 88, "11": 75}
        panneaux = J._panneaux(r)
        types = [p["type"] for p in panneaux]
        check("chiffres, courbe, frise, iPads et projets", types == ["stats", "chart", "timeline", "progress", "progress"], str(types))
        check("toutes les fenêtres sont valides pour l'interface", all(not isinstance(_prepare(p), str) for p in panneaux),
              str([_prepare(p) for p in panneaux if isinstance(_prepare(p), str)]))
        from jarvis_core.socle.util import ui_hook

        montre: list = []
        ui_hook.show = lambda kind, **d: montre.append((kind, d)) or True
        res = asyncio.run(J.journee.handler({"jour": r["date"]}))
        texte_res = res["content"][0]["text"]
        check("journee relit le rapport gardé et l'affiche", montre and montre[-1][0] == "display" and "Rapport du" in texte_res)
        res = asyncio.run(J.journee.handler({"jour": r["date"], "sans_ipads": True}))
        panneaux_vus = montre[-1][1]["panels"]
        check("sans_ipads (brief général) : ni fenêtre ni texte sur le temps d'écran des enfants",
              not any("iPad" in json.dumps(p, ensure_ascii=False) for p in panneaux_vus) and "iPad" not in res["content"][0]["text"],
              res["content"][0]["text"])
        res = asyncio.run(J.journee.handler({"jour": "2001-01-01"}))
        check("jour sans rapport : il le dit", res.get("is_error") and "pas de rapport" in res["content"][0]["text"])

    print("8. iPads : une alerte au-delà de 5 h, une fois par jour, iPads seulement")
    from jarvis_core.socle.config import foyer
    from jarvis_core.brain import tablettes

    foyer.tablets = lambda: {"binary_sensor.ipad_a": "iPad d'A", "binary_sensor.ipad_1": "iPad 1",
                             "binary_sensor.galaxy_tab": "Galaxy Tab S9"}
    check("seuls les iPads sont suivis", set(tablettes.ipads()) == {"binary_sensor.ipad_a", "binary_sensor.ipad_1"})
    tablettes.ETAT = Path(tempfile.mkdtemp()) / "prevenus.json"         # jamais l'état réel
    temps = {"iPad d'A": 301, "iPad 1": 120}
    tablettes.minutes = lambda: dict(temps)
    suivi = tablettes.Suivi()
    n = len(publies)
    suivi.verifier()
    nouveaux = publies[n:]
    check("au-delà de 5 h : une alerte p4 pour cet iPad seulement", len(nouveaux) == 1 and nouveaux[0].priorite == 4
          and "iPad d'A" in nouveaux[0].texte and "5 h 01" in nouveaux[0].texte, str([e.texte for e in nouveaux]))
    temps["iPad d'A"] = 360
    suivi.verifier()
    check("pas de répétition dans la journée", len(publies) == n + 1)
    check("ni après un redémarrage du Core (gardé sur disque)",
          (lambda s2: (s2.verifier(), len(publies) == n + 1)[1])(tablettes.Suivi()))
    os.environ["JARVIS_TABLETTE_MAX_MIN"] = "100"
    suivi.verifier()
    check("la limite se règle", len(publies) == n + 2 and "iPad 1" in publies[-1].texte)
    os.environ.pop("JARVIS_TABLETTE_MAX_MIN")

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
