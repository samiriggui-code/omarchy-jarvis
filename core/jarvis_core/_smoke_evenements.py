"""Évènements des modules (13/10, §5.2) : publier, ne pas se répéter, filtrer, et le veilleur qui prend la parole.

Sans réseau ni voix : un faux bureau reçoit les annonces, ntfy est simulé, le serveur HTTP du Core tourne en local.

    cd core && .venv/bin/python -m jarvis_core._smoke_evenements
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from urllib import request

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class FauxBureau:
    def __init__(self) -> None:
        self.dit: list[str] = []

    async def announce(self, texte: str, force: bool = False) -> None:
        self.dit.append(texte)


async def scenario() -> None:
    from jarvis_core.brain import evenements as E
    from jarvis_core.modules.corps.soi import evenements_tools as ET
    from jarvis_core.modules.communication.messages import ntfy_tools
    from jarvis_core.desktop.proactive import Proactive

    print("1. Publier, ne pas se répéter, filtrer")
    E._HISTO.clear()
    E._DERNIERS.clear()
    recus: list = []
    E.abonner(recus.append)
    ev = E.publier("reseau", "nouvel_appareil", "Un nouvel appareil vient de se connecter : la tablette.")
    check("publié et livré à l'abonné", ev is not None and recus and recus[-1] is ev)
    check("répété dans la fenêtre de repos : ignoré", E.publier("reseau", "nouvel_appareil",
                                                                  "Un nouvel appareil vient de se connecter : la tablette.") is None)
    check("même texte, autre clé : publié", E.publier("reseau", "nouvel_appareil", "Un nouvel appareil vient de se connecter : la tablette.",
                                                      cle="autre") is not None)
    check("texte vide : rien", E.publier("x", "y", "   ") is None)
    secret = "sk-ant-api03-" + "B" * 40
    ev = E.publier("imprimante", "finie", f"Impression finie, clé {secret}")
    check("un secret ne passe pas", ev is not None and secret not in ev.texte, ev.texte if ev else "")
    check("priorité bornée de 1 à 5", E.publier("x", "y", "trop", priorite=9).priorite == 5)
    lignes = E.JOURNAL.read_text(encoding="utf-8").splitlines()
    check("journal sur disque (600), sans données brutes", oct(E.JOURNAL.stat().st_mode)[-3:] == "600"
          and all("donnees" not in json.loads(x) for x in lignes) and secret not in "".join(lignes))
    autre_fil: list = []
    t = threading.Thread(target=lambda: autre_fil.append(E.publier("frigate", "personne", "Quelqu'un devant la porte.", priorite=4)))
    n = len(recus)
    t.start()
    t.join()
    await asyncio.sleep(0.05)
    check("publié depuis un autre fil : livré dans la boucle", autre_fil[0] is not None and len(recus) == n + 1)
    E.desabonner(recus.append)

    print("2. Le veilleur prend la parole")
    bureau = FauxBureau()
    p = Proactive(bureau)          # type: ignore[arg-type]
    E.abonner(p._sur_evenement)
    E.publier("plex", "de_retour", "Le serveur Plex est de nouveau en ligne.", priorite=3)
    await asyncio.sleep(0.05)
    check("présent : dit à voix haute", bureau.dit[-1:] == ["Le serveur Plex est de nouveau en ligne."], str(bureau.dit))
    n = len(bureau.dit)
    E.publier("mission", "terminee", "La mission est finie.", priorite=1)
    await asyncio.sleep(0.05)
    check("priorité 1 : noté, pas dit", len(bureau.dit) == n and E.historique(1)[0].source == "mission")
    envois: list = []
    ntfy_tools.disponible = lambda: True
    ntfy_tools.envoyer = lambda titre, msg, **k: envois.append((titre, msg, k)) or (True, "envoyé")
    p._idle_since = 0.0                                     # le propriétaire est absent
    E.publier("plex", "hors_ligne", "Le serveur Plex ne répond plus, monsieur.", priorite=4)
    E.publier("reseau", "nouvel_appareil", "Un appareil inconnu : une console.", priorite=3)
    await asyncio.sleep(0.05)
    check("absent : rien dit, tout gardé pour son retour", len(bureau.dit) == n and len(p._away_events) == 2, str(p._away_events))
    check("absent + alerte (p4) : téléphone par ntfy, une seule fois", len(envois) == 1 and "Plex" in envois[0][1]
          and envois[0][2].get("priorite") == 4, str(envois))
    await p._welcome_back(3600)
    check("au retour : les évènements dans l'accueil", "Plex ne répond plus" in bureau.dit[-1] and "console" in bureau.dit[-1])
    E.desabonner(p._sur_evenement)

    print("3. L'outil evenements")
    sortie = await ET.evenements.handler({"heures": 1})
    txt = json.dumps(sortie, ensure_ascii=False)
    check("liste, alertes d'abord", txt.index("Plex ne répond plus") < txt.index("console"), txt[:200])
    sortie = await ET.evenements.handler({"source": "frigate"})
    check("filtre par source", "devant la porte" in json.dumps(sortie, ensure_ascii=False)
          and "Plex" not in json.dumps(sortie, ensure_ascii=False))

    print("4. POST /v1/events (serveur du Core)")
    from jarvis_core.modules.satellites.satellite_salon import salon_ingest

    async def rien(_d):
        return {"ok": True}

    os.environ.pop("JARVIS_SALON_TOKEN", None)
    serveur = salon_ingest.start_salon_ingest(asyncio.get_running_loop(), rien, host="127.0.0.1", port=0)
    url = f"http://127.0.0.1:{serveur.server_address[1]}/v1/events"

    def poster(corps: dict, jeton: str = "") -> tuple[int, dict]:
        req = request.Request(url, data=json.dumps(corps).encode(), method="POST",
                              headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {jeton}"} if jeton else {})})
        try:
            with request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except request.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    code, _ = await asyncio.to_thread(poster, {"source": "imprimante", "texte": "Impression finie."})
    check("sans jeton réglé : route fermée (403)", code == 403, str(code))
    os.environ["JARVIS_SALON_TOKEN"] = "jeton-de-test"
    code, _ = await asyncio.to_thread(poster, {"source": "imprimante", "texte": "Impression finie."})
    check("mauvais jeton : 401", code == 401, str(code))
    code, r = await asyncio.to_thread(poster, {"source": "imprimante", "type": "finie", "texte": "Impression finie.", "priorite": 3},
                                      "jeton-de-test")
    await asyncio.sleep(0.05)
    check("bon jeton : publié", code == 200 and r.get("publie") is True and E.historique(1)[0].source == "imprimante", str(r))
    code, r = await asyncio.to_thread(poster, {"source": "imprimante"}, "jeton-de-test")
    check("sans texte : 400", code == 400, str(code))
    serveur.shutdown()
    os.environ.pop("JARVIS_SALON_TOKEN", None)

    print("5. Le veilleur publie au lieu de parler")
    source = Path(__file__).with_name("desktop") / "proactive.py"
    code_src = source.read_text(encoding="utf-8")
    check("réseau et Plex passent par publier", code_src.count("publier(") >= 3 and "await self._say(\n" not in code_src)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.brain import evenements as E
    from jarvis_core.modules.corps.soi import evenements_tools as ET

    E.JOURNAL = Path(tempfile.mkdtemp(prefix="smoke-evenements-")) / "evenements.jsonl"
    asyncio.run(scenario())
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
