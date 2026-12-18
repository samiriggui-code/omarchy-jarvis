"""Séance guidée de Victoria et minuteurs de Gaston (13/10) : de bout en bout, horloge et systemd simulés.

Rien n'est affiché, rien n'est lancé (ni systemd-run, ni voix) : les scènes et les commandes sont relevées.

    cd core && .venv/bin/python -m jarvis_core._smoke_seance
"""
from __future__ import annotations

import asyncio
import logging
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def texte(r) -> str:
    return " ".join(p.get("text", "") for p in r.get("content") or [])


SEANCE = {"action": "presenter", "titre": "Renfo maison", "semaine": 1, "niveau": "débutant",
          "echauffement": [{"nom": "Rotations des épaules", "duree_s": 30}, {"nom": "Montées de genoux", "repetitions": 10}],
          "exercices": [{"nom": "Squats", "repetitions": 12, "series": 2, "repos_s": 40, "consigne": "genoux dans l'axe"},
                        {"nom": "Gainage", "duree_s": 30, "series": 1, "repos_s": 0}],
          "retour_au_calme": [{"nom": "Étirement des cuisses", "duree_s": 30}]}


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.modules.famille.personas import seance_tools as S
    from jarvis_core.socle.util import ui_hook

    scenes: list[dict] = []
    ui_hook.show = lambda kind, **d: scenes.append({"kind": kind, **d}) or True
    horloge = [1000.0]
    S.horloge = lambda: horloge[0]
    run = lambda a: asyncio.run(S.seance.handler(a))  # noqa: E731

    print("1. Présentation")
    check("séance sans échauffement refusée", run({"action": "presenter", "exercices": [{"nom": "Squats", "repetitions": 10}]})
          .get("is_error") is True)
    check("exercice sans répétitions ni durée refusé", run({**SEANCE, "exercices": [{"nom": "Squats"}]}).get("is_error") is True)
    check("action avant toute séance refusée", run({"action": "suivant"}).get("is_error") is True)
    r = run(SEANCE)
    check("la présentation part au cerveau", "Renfo maison" in texte(r) and "échauffement" in texte(r), texte(r)[:120])
    genres = [e["genre"] for e in S._S["etapes"]]
    check("ordre : intro, échauffement, série 1, repos, série 2, repos, gainage, retour au calme, bilan",
          genres == ["intro", "echauffement", "echauffement", "exercice", "repos", "exercice", "repos", "exercice", "calme", "fin"],
          str(genres))
    check("minuteur d'un exercice compté estimé (3 s par répétition, 20 s au moins)",
          S._S["etapes"][2]["duree"] == 30 and S._S["etapes"][3]["duree"] == 36)
    d = scenes[-1]
    check("affiché par la scène display existante, quatre fenêtres", d["kind"] == "display" and len(d["panels"]) == 4)
    check("titres de fenêtres fixes (mises à jour sur place)",
          [p["title"] for p in d["panels"]] == ["Exercice en cours", "Minuteur", "Programme", "Séance"])
    from jarvis_core.modules.corps.interface.display_tools import TYPES

    check("seulement des composants existants", all(p["type"] in TYPES for p in d["panels"]))

    print("2. Enchaînement par le minuteur")
    check("pas d'étape suivante avant la fin du commentaire", S.prochaine() is None)
    check("intro sans minuteur : la suite tout de suite", S.armer() == 0.0)
    p = S.prochaine()
    check("puis l'échauffement", p and "Échauffement" in p and "Rotations des épaules" in p, (p or "")[:100])
    check("le minuteur ne part qu'après le commentaire", S.reste() is None)
    check("Victoria a fini : minuteur de 30 s", S.armer() == 30.0)
    check("la scène montre le minuteur en cours", scenes[-1]["panels"][1]["subtitle"] == "en cours"
          and scenes[-1]["panels"][1]["value"] == 30)
    horloge[0] += 10
    check("à 10 s : pas encore la suite", S.prochaine() is None and abs(S.reste() - 20) < 0.01)
    check("armer deux fois ne relance pas le minuteur", abs(S.armer() - 20) < 0.01)
    horloge[0] += 20
    p = S.prochaine()
    check("minuteur écoulé : l'étape suivante", p and "Montées de genoux" in p and "fini" in p, (p or "")[:100])
    check("une relance en double n'avance pas deux fois", S.prochaine() is None and S._S["i"] == 2)

    print("3. Pause et reprise")
    S.armer()
    horloge[0] += 12
    S.pause()
    check("pause : plus en cours, minuteur figé à 18 s", not S.en_cours() and S.reste() is None and abs(S._S["restant"] - 18) < 0.01)
    check("la scène dit « en pause »", scenes[-1]["panels"][1]["subtitle"] == "en pause")
    horloge[0] += 300
    check("en pause : rien ne s'enchaîne, même longtemps après", S.prochaine() is None and S.armer() is None)
    r = run({"action": "reprendre"})
    check("reprendre : la séance repart", S.en_cours() and "reprend" in texte(r))
    check("le minuteur repart d'où il s'était figé", abs(S.armer() - 18) < 0.01)
    from jarvis_core.modules.corps.soi import presentation

    presentation.tour_pause()
    check("on parle (presentation.tour_pause) : la séance se met en pause aussi", not S.en_cours())
    run({"action": "reprendre"})
    S.armer()
    horloge[0] += 18
    p = S.prochaine()
    check("puis les squats, série 1 sur 2", p and "Squats" in p and "série 1 sur 2" in p and "genoux dans l'axe" in p, (p or "")[:140])

    print("4. Navigation à la voix")
    r = run({"action": "suivant"})
    check("suivant (« fini ») : le repos", "Repos de 40 secondes" in texte(r) and "Squats" in texte(r))
    r = run({"action": "precedent"})
    check("precedent : retour aux squats", "Squats" in texte(r) and S._S["etapes"][S._S["i"]]["genre"] == "exercice")
    r = run({"action": "repeter"})
    check("repeter : la même étape", S._S["i"] == 3)
    r = run({"action": "pause"})
    check("pause à la voix", not S.en_cours() and "pause" in texte(r))
    run({"action": "reprendre"})
    programme = scenes[-1]["panels"][2]["items"]
    check("programme : les étapes faites sont cochées", [x["done"] for x in programme][:3] == [True, True, False])

    print("5. Jusqu'au bilan, puis la fin")
    for _ in range(10):
        if S._S["etapes"][S._S["i"]]["genre"] == "fin":
            break
        S.armer()
        horloge[0] += 100
        S.prochaine()
    check("on arrive au bilan : ressenti de 1 à 10", S._S["etapes"][S._S["i"]]["genre"] == "fin" and "1 à 10" in S.consigne(S._S["i"]))
    S.armer()
    check("après le bilan : la séance est finie", S.prochaine() is None and not S.en_cours())

    print("6. Arrêt (douleur)")
    run(SEANCE)
    scenes.clear()
    r = run({"action": "arreter"})
    fermees = [s["id"] for s in scenes if s["kind"] == "ui_layout" and s.get("op") == "fermer"]
    check("arrêter : fenêtres fermées", fermees == S._ids(), str(fermees))
    check("arrêter : médecin conseillé en cas de douleur", "médecin" in texte(r))
    check("arrêtée : plus rien ne s'enchaîne", not S.en_cours() and S.armer() is None and S.prochaine() is None)

    print("7. Branchements")
    from jarvis_core.brain import omarchy_tools as O

    noms = {t.name for t in O.TOOLS}
    check("seance et minuteur déclarés dans TOOLS", {"seance", "minuteur"} <= noms)
    check("et hors du socle", not ({"seance", "minuteur"} & O.SOCLE))
    from jarvis_core.desktop import agent as A

    run(SEANCE)
    check("bureau : pendant la séance, seul « Hey Jarvis » interrompt", A._tour_on() is True)
    check("bureau : seance ouvre l'interface", "seance" in A._VISUAL_TOOLS)
    check("bureau : l'enchaînement de la séance existe", callable(getattr(A.DesktopAgent, "_seance_step", None)))
    run({"action": "arreter"})
    check("séance arrêtée : le bureau n'est plus en mode séance", A._tour_on() is False)

    print("8. Minuteurs de Gaston")
    from jarvis_core.modules.famille.personas import minuteur_tools as M
    from jarvis_core.modules.communication.agenda import reminder_tools as R

    cmds: list[tuple] = []

    async def faux(*argv, **_):
        cmds.append(argv)
        return 0, ""
    M.lancer_cmd = faux
    with tempfile.TemporaryDirectory() as d:
        R.SCRIPT = Path(d) / "rappel.sh"          # le vrai script n'est pas touché
        mr = lambda a: asyncio.run(M.minuteur.handler(a))  # noqa: E731
        check("durée absente refusée", mr({"action": "lancer", "libelle": "pour rien"}).get("is_error") is True)
        r = mr({"action": "lancer", "minutes": 12, "libelle": "pour les pâtes"})
        check("« lance 12 minutes pour les pâtes »", "12 minutes" in texte(r) and not r.get("is_error"), texte(r))
        argv = cmds[-1]
        check("systemd-run --user --on-active=720s, comme les rappels", argv[:3] == ("systemd-run", "--user", "--quiet")
              and "--on-active=720s" in argv and argv[4].startswith("--unit=jarvis-minuteur-pour-les-pates-"))
        check("le script des rappels (announce par l'orbe) est réutilisé", argv[5] == str(R.SCRIPT) and R.SCRIPT.exists()
              and "announce" in R.SCRIPT.read_text())
        check("la phrase dite à la fin", argv[7] == "Le minuteur pour les pâtes est terminé : 12 minutes, c'est l'heure !", argv[7])
        r = mr({"action": "lancer", "minutes": 1.5, "libelle": "du four"})
        check("un deuxième en même temps", "1 minute 30 secondes" in texte(r) and "1 autre(s)" in texte(r), texte(r))
        mr({"action": "lancer", "secondes": 600, "libelle": "du riz"})
        r = mr({"action": "liste"})
        check("liste : du plus proche au plus lointain", texte(r).index("du four") < texte(r).index("du riz") < texte(r).index("pâtes"),
              texte(r))
        emit, ui_hook.emit = ui_hook.emit, (lambda *_a, **_k: None)
        n = len(scenes)
        mr({"action": "liste"})
        f = next((x for x in scenes[n:] if x.get("title") == "Minuteurs"), None)
        check("la fenêtre des minuteurs s'affiche (tableau + écoulé)", f is not None and len(f["panels"][0]["rows"]) == 3
              and f["panels"][1]["type"] == "progress", str(scenes[n:])[:200])
        ui_hook.emit = emit
        r = mr({"action": "annuler", "libelle": "riz"})
        check("annuler celui du riz : systemctl stop de son minuteur", "1 minuteur(s) annulé(s)" in texte(r)
              and cmds[-1][:3] == ("systemctl", "--user", "stop") and "du-riz" in cmds[-1][3] and cmds[-1][3].endswith(".timer"))
        check("annuler un minuteur inconnu refusé", mr({"action": "annuler", "libelle": "gâteau"}).get("is_error") is True)
        unite_four = next(m["unite"] for m in M.actifs() if m["libelle"] == "du four")
        M._M[unite_four]["fin"] = time.time() - 1                 # le four a sonné
        check("un minuteur fini disparaît de la liste", [m["libelle"] for m in M.actifs()] == ["pour les pâtes"])
        r = mr({"action": "annuler", "tous": True})
        check("annuler tous", "1 minuteur(s) annulé(s)" in texte(r) and M.actifs() == [])

        async def echec(*argv, **_):
            return 1, "Failed to start transient timer unit"
        M.lancer_cmd = echec
        check("échec de systemd-run signalé", mr({"action": "lancer", "minutes": 3}).get("is_error") is True)

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
