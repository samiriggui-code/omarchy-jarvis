"""Programmes des personas (14/10, §5.7) : carnets, rituels proposés par le veilleur, déclencheurs et relais des fiches.

Sans appel à Claude, sans interface, sans rien écrire hors d'un dossier temporaire.

    cd core && .venv/bin/python -m jarvis_core._smoke_personas_programmes
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import time
from datetime import datetime
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.modules.famille.personas import carnets as C
    from jarvis_core.modules.famille.personas import personas as P
    from jarvis_core.modules.famille.personas import personas_fiches as F
    from jarvis_core.modules.famille.personas import rituels as R

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        C.DOSSIER = d / "carnets"
        R.ETAT = d / "rituels.json"
        P._PEOPLE = d / "people.json"
        P._PERSONAS = d / "personas.json"
        P._DIR = d
        P._SESSION_FILE = d / "session.json"
        P._state.update(persona=None, persona_t=0.0, speaker=None, speaker_t=0.0)   # jamais le personnage actif dans la maison

        print("1. Le carnet")
        check("vide au départ", C.resume("conteur", "lea") == "")
        C.programme("conteur", "lea", nom="La saga du dragon", total=5)
        C.noter("conteur", "lea", "Soir 1 : Pip le dragon et sa boîte bleue")
        C.programme("conteur", "lea", avancer=True, detail="Pip ouvre la boîte bleue")
        r = C.resume("conteur", "lea")
        check("programme, étape et dernière scène", "« La saga du dragon », étape 2 sur 5" in r and "boîte bleue" in r, r)
        C.programme("conteur", "lea", etape=6)
        check("programme terminé : il propose la suite", "programme terminé" in C.resume("conteur", "lea"))
        C.programme("conteur", "lea", nom="La saga de la souris")
        check("un nouveau nom repart de l'étape 1", C.lire("conteur", "lea")["programme"]["etape"] == 1)
        C.preference("chef", "maison", "allergies", "arachides")
        check("préférence du foyer", "allergies = arachides" in C.resume("chef", "maison"))
        C.preference("chef", "maison", "allergies", "")
        check("une valeur vide l'oublie", "allergies" not in C.lire("chef", "maison")["preferences"])
        f = C.chemin("../../etc", "../passwd")
        check("pas de sortie du dossier des carnets", str(f).startswith(str(C.DOSSIER)) and ".." not in f.parts, str(f))
        for _ in range(120):
            C.noter("coach", "proprietaire", "séance")
        check("historique borné à 100 lignes", len(C.lire("coach", "proprietaire")["historique"]) == 100)
        try:
            C.programme("coach", "x", avancer=True)
            check("avancer sans programme : refusé", False)
        except ValueError:
            check("avancer sans programme : refusé", True)

        print("2. Les fiches : rituels, déclencheurs, relais, carnet")
        fiches = F.charger()
        check("Marie : rituel du coucher planifié, pour les enfants", any(
            isinstance(x, dict) and x["id"] == "coucher" and x["pour"] == "enfants" for x in fiches["conteur"]["rituels"]))
        check("Gaston : menu du samedi envoyé sur le téléphone, carnet du foyer", fiches["chef"]["carnet"] == "maison" and any(
            isinstance(x, dict) and x["id"] == "menu" and x.get("telephone") for x in fiches["chef"]["rituels"]))
        check("Gaston : carnet et notifier dans ses outils", {"carnet", "notifier"} <= set(fiches["chef"]["outils"]))
        check("chaque persona a ses déclencheurs", all(f["declencheurs"] for f in fiches.values()))
        check("rituel invalide refusé (heure)", F.valider_rituel({"id": "x1", "propose": "p", "quand": {"heure": "25:00"}}))
        check("rituel invalide refusé (jour)", F.valider_rituel({"id": "x1", "propose": "p", "quand": {"jours": ["lundi"], "heure": "10:00"}}))
        check("rituel valide accepté", F.valider_rituel({"id": "x1", "propose": "p", "quand": {"heure": "10:00"}}) is None)
        check("une fiche avec un mauvais rituel est refusée", F.valider("t", {
            "costume": {"nom": "T"}, "mission": "m", "mode": "court", "rituels": [{"id": "x"}]}) is not None)
        check("les relais visent des personas existants", all(
            r["vers"] in fiches for f in fiches.values() for r in f["relais"]))
        from jarvis_core.modules.famille.personas import persona_tools as PT

        desc = PT.persona.description
        check("l'outil persona donne qui appeler", "conteur ← « raconte une histoire »" in desc
              and "chef ← « qu'est-ce qu'on mange »" in desc, desc[-300:])

        print("3. Les rituels du jour")
        P.upsert_person("Léa", age=7, horaires={"coucher": "20:30"})
        P.upsert_person("Zoé", age=10, horaires={"coucher": "21:00"})
        P.upsert_person("Adulte", age=40, horaires={"coucher": "23:00"})
        P.upsert_person("Léa", horaires={"coucher": "pas une heure"})
        check("horaire invalide ignoré", P.people()["lea"]["horaires"]["coucher"] == "20:30")
        tous = P.personas()
        samedi = datetime(2026, 10, 17, 20, 35)
        occ = R.occurrences(tous, P.people(), samedi.date())
        coucher = [r for r in occ if r.persona == "conteur"]
        check("un coucher par enfant, à son heure ; pas pour l'adulte",
              sorted((r.prenom, r.heure.strftime("%H:%M")) for r in coucher) == [("Léa", "20:30"), ("Zoé", "21:00")],
              str([(r.prenom, r.heure) for r in coucher]))
        check("le samedi : le menu de Gaston, pas le dîner de semaine",
              {r.uid for r in occ if r.persona == "chef"} == {"chef|menu"})
        dus = R.dus(samedi, tous, P.people())
        check("20 h 35 : l'histoire de Léa est due, pas celle d'Zoé", [r.prenom for r in dus if r.persona == "conteur"] == ["Léa"])
        check("le prénom est mis dans la phrase", R.texte(dus[0]) == "C'est l'heure de l'histoire de Léa : j'appelle Marie ?",
              R.texte(dus[0]))
        c = R.consigne(dus[0])
        check("la consigne PROPOSE, et n'appelle Marie qu'après un oui",
              "Propose-le en UNE phrase" in c and "S'il accepte, appelle persona switch conteur" in c
              and "people speaking Léa" in c and "n'insiste pas" in c, c)
        R.marquer(dus[0].uid, samedi.date())
        check("une fois par jour", not [r for r in R.dus(samedi, tous, P.people()) if r.prenom == "Léa"])
        check("hors de la fenêtre : plus dû", not [r for r in R.dus(datetime(2026, 10, 17, 21, 50), tous, P.people())
                                                   if r.prenom == "Zoé"])
        check("le lendemain : de nouveau dû", [r.prenom for r in R.dus(datetime(2026, 10, 18, 20, 31), tous, P.people())
                                               if r.persona == "conteur"] == ["Léa"])
        import os

        os.environ["JARVIS_RITUELS"] = "0"
        check("JARVIS_RITUELS=0 : rien", R.dus(samedi, tous, P.people()) == [])
        os.environ.pop("JARVIS_RITUELS")

        print("4. Le veilleur")
        from jarvis_core.socle.util import ui_hook
        from jarvis_core.modules.communication.messages import ntfy_tools
        from jarvis_core.desktop import proactive as V

        consignes: list[str] = []
        envois: list[tuple] = []
        ui_hook.prompt = consignes.append
        ntfy_tools.disponible = lambda: True
        ntfy_tools.envoyer = lambda *a, **k: envois.append((a, k)) or (True, "")
        R.ETAT = d / "rituels2.json"
        v = V.Proactive(object())
        lundi = datetime(2026, 10, 19, 17, 35)
        asyncio.run(v._check_rituels(lundi))
        check("quelqu'un est là : le dîner de Gaston est proposé", len(consignes) == 1 and "Gaston" in consignes[0])
        asyncio.run(v._check_rituels(lundi))
        check("pas deux fois", len(consignes) == 1)
        P._state.update(persona="historien", persona_t=time.time())
        asyncio.run(v._check_rituels(datetime(2026, 10, 19, 20, 31)))
        check("un persona est actif : on attend", len(consignes) == 1 and not R._etat().get("conteur|coucher|lea"))
        P._state.update(persona=None)
        v._idle_since = time.monotonic()
        asyncio.run(v._check_rituels(datetime(2026, 10, 19, 20, 32)))
        check("personne là, rituel sans téléphone : on attend son retour", len(consignes) == 1 and not envois
              and not R._etat().get("conteur|coucher|lea"))
        asyncio.run(v._check_rituels(datetime(2026, 10, 24, 10, 5)))
        check("personne là, menu du samedi : envoyé sur le téléphone, une fois", len(envois) == 1
              and "menu de la semaine" in envois[0][0][1] and R._etat().get("chef|menu") == "2026-10-24")
        v._idle_since = None
        asyncio.run(v._check_rituels(datetime(2026, 10, 19, 20, 33)))
        check("il revient dans la fenêtre : l'histoire est proposée", len(consignes) == 2 and "Léa" in consignes[1])

        print("5. Le contexte et les outils")
        P._state.update(persona="conteur", persona_t=time.time())
        P.set_speaker("Léa")
        C.programme("conteur", "lea", nom="La saga de Pip", total=5, detail="Pip a trouvé la clé")
        bloc = P.context_block()
        check("Marie lit le carnet de Léa", "[CARNET de lea : programme « La saga de Pip »" in bloc and "Pip a trouvé la clé" in bloc,
              bloc[:200])
        P._state.update(persona="chef", persona_t=time.time())
        check("Gaston lit le carnet du foyer", "[CARNET du foyer" in P.context_block())
        P._state.update(persona="historien", persona_t=time.time())
        check("Charles peut proposer de passer la main à Ève", "à Ève pour trois questions" in P.context_block())
        P._state.update(persona="scientifique", persona_t=time.time())
        P.set_speaker(None)
        r = asyncio.run(PT.carnet.handler({"action": "programme", "nom": "Les 10 expériences", "total": 10}))
        check("outil carnet : programme du propriétaire par défaut", not r.get("is_error")
              and "pour proprietaire" in r["content"][0]["text"], r["content"][0]["text"])
        r = asyncio.run(PT.carnet.handler({"action": "noter", "persona": "coach", "proche": "Léa", "texte": "séance 1, 6/10"}))
        check("outil carnet : persona et proche donnés", "séance 1" in C.resume("coach", "lea"), r["content"][0]["text"])
        from jarvis_core.socle.util import _proc

        vrai = _proc._child
        _proc._child = lambda: True
        r = asyncio.run(PT.people.handler({"action": "upsert", "name": "Léa", "horaires": {"coucher": "23:59"}}))
        check("un enfant ne change pas son heure de coucher", r.get("is_error") and P.people()["lea"]["horaires"]["coucher"] == "20:30")
        _proc._child = vrai
        P._state.update(persona=None, speaker=None)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
