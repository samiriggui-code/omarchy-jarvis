"""La commande `jarvis` (chantier « Jarvis structuré », étape 11) : installer, vérifier et faire tourner Jarvis.

    jarvis etat [--json]                 services, ports, réglages clés, modules, connexions, experts, automatisations
    jarvis verifier [--lies]             make verifier, puis la série phase0 (et les tests liés aux fichiers modifiés)
    jarvis config [montrer]              les réglages en vigueur (jarvis.toml, sinon l'environnement, sinon le défaut)
    jarvis config valider [fichier]      jarvis.toml contre le schéma : clés inconnues, valeurs hors bornes, modules, MCP
    jarvis config get <section.cle>      une valeur et d'où elle vient
    jarvis config set <section.cle> <v>  validée par le schéma ; un réglage verrouillé se change dans le fichier
    jarvis init [--creer]                les dossiers de données manquants (à blanc par défaut)
    jarvis installer [--poser] [--cible] unités, raccourcis et commandes (à blanc par défaut, voir installation.py)
    jarvis run [--force]                 le Core au premier plan (refusé si le service jarvis-core tourne déjà)

`etat` ne démarre rien et n'ouvre aucune connexion : systemd est lu par `systemctl --user show`, les ports par la
table du noyau (/proc/net/tcp), le reste dans les fichiers. Lancé par `omarchy/bin/jarvis` ou
`cd core && .venv/bin/python -m jarvis_core.cli …`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

DEPOT = Path(__file__).resolve().parents[2]
CORE = DEPOT / "core"
UNITES = DEPOT / "omarchy" / "systemd"
PYTHON = CORE / ".venv" / "bin" / "python"
SERVICE_CORE = "jarvis-core.service"
# Les réglages montrés par `etat` : les interrupteurs du chantier, tous coupés ou « classique » par défaut.
REGLAGES_CLES = ("voix.moteur", "cerveau.experts", "veilleur.automatisations")

Lanceur = Callable[[Sequence[str], Path | None], int]
Systemctl = Callable[[Sequence[str]], str]

# Les dossiers de données (depuis $HOME), tous privés. Le code les crée aussi à leur premier usage : `init` les pose
# d'avance sur une machine neuve. Les fichiers (jarvis.toml, foyer.json…) ne sont jamais créés ici.
DOSSIERS: tuple[tuple[str, str], ...] = (
    (".config/jarvis", "jarvis.toml, foyer, appareils, tablette"),
    (".config/jarvis/projets", "fiches de lancement des projets (atelier)"),
    (".local/share/jarvis", "données de Jarvis"),
    (".local/share/jarvis/memoire", "index de la mémoire (SQLite FTS5)"),
    (".local/share/jarvis/fil", "fil de la conversation"),
    (".local/share/jarvis/conversations", "conversations gardées"),
    (".local/share/jarvis/automatisations", "automatisations et leur historique"),
    (".local/share/jarvis/artifacts", "artefacts (pages générées)"),
    (".local/share/jarvis/speakers", "empreintes vocales (sans audio)"),
    (".local/state/jarvis", "journaux et état : réglages, voix, évènements"),
)


# ── Petits outils ────────────────────────────────────────────────────────────────────────────────────────────────────


def _systemctl(args: Sequence[str]) -> str:
    """`systemctl --user …` en lecture ; texte vide si systemd est absent ou ne répond pas."""
    try:
        r = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout


def _lancer(argv: Sequence[str], cwd: Path | None) -> int:
    """Une commande au premier plan, sa sortie à l'écran ; rend son code."""
    try:
        return subprocess.run(list(argv), cwd=cwd, check=False).returncode
    except OSError as exc:
        print(f"impossible de lancer {argv[0]} : {exc}", file=sys.stderr)
        return 127


def _taire_journal() -> None:
    logging.basicConfig(level=logging.ERROR, format="[%(name)s] %(message)s")
    logging.getLogger("jarvis").setLevel(logging.ERROR)


def preparer_config(env_fichier: Path | None = None) -> None:
    """Comme au démarrage du Core, mais pour ce processus seul : `core/.env` (sans écraser l'environnement), puis
    jarvis.toml par-dessus. Rien n'est écrit ; aucun secret n'est lu ni montré."""
    from jarvis_core.socle.config import config

    for cle, valeur in config.lire_dotenv(env_fichier or config.env_par_defaut()).items():
        os.environ.setdefault(cle, valeur)
    config.appliquer()


# ── etat ─────────────────────────────────────────────────────────────────────────────────────────────────────────────


def unites_attendues(dossier: Path = UNITES) -> list[str]:
    """Les unités que le dépôt fournit (omarchy/systemd) : la liste vient des fichiers, pas d'ici."""
    return sorted(p.name for p in dossier.iterdir() if p.suffix in (".service", ".timer"))


def _blocs_show(texte: str) -> dict[str, dict[str, str]]:
    """La sortie de `systemctl show -p Id,…` (un bloc par unité, séparés par une ligne vide) → {Id: {clé: valeur}}."""
    blocs: dict[str, dict[str, str]] = {}
    for bloc in texte.strip().split("\n\n"):
        d = dict(ligne.split("=", 1) for ligne in bloc.splitlines() if "=" in ligne)
        if d.get("Id"):
            blocs[d["Id"]] = d
    return blocs


def etat_services(unites: Sequence[str], systemctl: Systemctl = _systemctl) -> list[dict[str, str]]:
    sortie = systemctl(["show", "--property=Id,LoadState,ActiveState,UnitFileState", *unites]) if unites else ""
    blocs = _blocs_show(sortie)
    lignes = []
    for u in unites:
        b = blocs.get(u)
        if b is None:
            lignes.append({"unite": u, "installee": "inconnu", "actif": "inconnu", "au_demarrage": "inconnu"})
            continue
        lignes.append(
            {
                "unite": u,
                "installee": "non" if b.get("LoadState") == "not-found" else "oui",
                "actif": b.get("ActiveState") or "inconnu",
                "au_demarrage": b.get("UnitFileState") or "—",
            }
        )
    return lignes


def etat_ports(ecoute: set[int] | None, environ: dict[str, str] | None = None) -> list[dict[str, Any]]:
    from jarvis_core.surfaces import ports as P

    return [
        {
            "port": (n := p.effectif(environ)),
            "nom": p.nom,
            "service": p.service,
            "ecoute": p.ecoute,
            "ouvert": None if ecoute is None else n in ecoute,
        }
        for p in P.PORTS
    ]


def etat_reglages() -> dict[str, Any]:
    from jarvis_core.connexions.mcp import client as mcp
    from jarvis_core.socle.config import config

    serveurs, erreurs = mcp.declares()
    return {
        "fichier": str(config.chemin()),
        "existe": config.fichier_existe(),
        "ecrits": sum(1 for r in config.SCHEMA if config.ecrit(r.id)),
        "cles": {i: {"valeur": config.get(i), "source": config.source(i)} for i in REGLAGES_CLES},
        "mcp": {"serveurs": [s.nom for s in serveurs], "erreurs": erreurs},
    }


def etat_modules() -> dict[str, Any]:
    from jarvis_core.socle.registre import modules as M

    tous = [m for d in M.etat_modules() for m in d["modules"]]
    return {
        "total": len(tous),
        "actifs": sum(1 for m in tous if m["actif"]),
        "coupes": sorted(m["module"] for m in tous if not m["actif"]),
        "outils": sum(len(m["outils"]) for m in tous),
    }


def etat_connexions() -> list[dict[str, Any]]:
    from jarvis_core.socle.registre import connexions as C
    from jarvis_core.socle.registre import modules_sante as S

    sortie = []
    for c in C.connexions():
        try:
            manquants = S.besoins(c)["manquants"]
        except Exception as exc:  # noqa: BLE001 — un besoin illisible n'efface pas la liste
            manquants = [f"illisible ({type(exc).__name__})"]
        sortie.append({"connexion": c.id, "nom": c.nom, "manquants": manquants})
    return sortie


def etat_experts() -> dict[str, Any]:
    from jarvis_core.agents import chargeur
    from jarvis_core.socle.config import config

    b = chargeur.charger()
    return {
        "allumes": bool(config.get("cerveau.experts")),
        "experts": sorted(b.experts),
        "equipes": sorted(b.equipes),
        "personnalites": len(b.personnalites),
        "erreurs": list(b.erreurs),
    }


def etat_automatisations() -> dict[str, Any]:
    from jarvis_core.automatisation import modele
    from jarvis_core.socle.config import config

    tout = modele.charger()
    return {
        "allumees": bool(config.get("veilleur.automatisations")),
        "fichier": str(modele.dossier()),
        "total": len(tout),
        "actives": sum(1 for a in tout.values() if a.actif),
    }


def etat_journal_garde() -> dict[str, Any]:
    """Le journal chaîné de la garde (`socle/securite/journal.py`) : allumé ou non, et sa chaîne relue."""
    from dataclasses import asdict

    from jarvis_core.socle.securite import journal

    return {"actif": journal.actif(), "fichier": str(journal.chemin_par_defaut()), **asdict(journal.verifier())}


def collecter(systemctl: Systemctl = _systemctl, ecoute: set[int] | None | bool = True) -> dict[str, Any]:
    """Tout l'état, en lecture seule. Une partie illisible est notée, elle n'empêche pas les autres."""
    from jarvis_core.surfaces import ports as P

    ouverts = P.en_ecoute() if ecoute is True else (None if ecoute is False else ecoute)
    parties: dict[str, Callable[[], Any]] = {
        "services": lambda: etat_services(unites_attendues(), systemctl),
        "ports": lambda: etat_ports(ouverts),
        "reglages": etat_reglages,
        "modules": etat_modules,
        "connexions": etat_connexions,
        "experts": etat_experts,
        "automatisations": etat_automatisations,
        "journal_garde": etat_journal_garde,
    }
    sortie: dict[str, Any] = {}
    for nom, lire in parties.items():
        try:
            sortie[nom] = lire()
        except Exception as exc:  # noqa: BLE001 — l'état doit toujours s'afficher, même partiel
            sortie[nom] = {"erreur": f"{type(exc).__name__} : {exc}"}
    return sortie


def _oui(v: Any) -> str:
    return {True: "oui", False: "non", None: "?"}.get(v, str(v))


def afficher(e: dict[str, Any]) -> str:
    """L'état en clair, en français."""
    out: list[str] = []
    for nom, valeur in e.items():
        if isinstance(valeur, dict) and "erreur" in valeur:
            out.append(f"\n{nom.capitalize()} : illisible ({valeur['erreur']})")
    if isinstance(e.get("services"), list):
        out.append("\nServices (omarchy/systemd)")
        out += [
            f"  {s['unite']:<30} {s['actif']:<10} démarrage : {s['au_demarrage']:<10} installé : {s['installee']}"
            for s in e["services"]
        ]
    if isinstance(e.get("ports"), list):
        out.append("\nPorts")
        out += [
            f"  {p['port']:<6} {_oui(p['ouvert']):<4} {p['service']:<17} {p['ecoute']:<13} {p['nom']}"
            for p in e["ports"]
        ]
    r = e.get("reglages")
    if isinstance(r, dict) and "erreur" not in r:
        out.append(f"\nRéglages : {r['fichier']} ({'présent' if r['existe'] else 'absent'}, {r['ecrits']} écrits)")
        out += [
            f"  {i:<26} {_oui(v['valeur']) if isinstance(v['valeur'], bool) else v['valeur']!s:<10} ({v['source']})"
            for i, v in r["cles"].items()
        ]
        mcp = r["mcp"]
        out.append(
            f"  serveurs MCP extérieurs : {', '.join(mcp['serveurs']) or 'aucun'}"
            + (f" ; erreurs : {'; '.join(mcp['erreurs'])}" if mcp["erreurs"] else "")
        )
    m = e.get("modules")
    if isinstance(m, dict) and "erreur" not in m:
        out.append(
            f"\nModules : {m['actifs']}/{m['total']} actifs, {m['outils']} outils"
            + (f" ; coupés : {', '.join(m['coupes'])}" if m["coupes"] else "")
        )
    if isinstance(e.get("connexions"), list):
        out.append("\nConnexions")
        out += [
            f"  {c['connexion']:<16} {'prête' if not c['manquants'] else 'manque : ' + ', '.join(c['manquants'])}"
            for c in e["connexions"]
        ]
    x = e.get("experts")
    if isinstance(x, dict) and "erreur" not in x:
        out.append(
            f"\nExperts : {'allumés' if x['allumes'] else 'coupés'} (cerveau.experts) ; {len(x['experts'])} experts, "
            f"{len(x['equipes'])} équipes, {x['personnalites']} personnalités"
            + (f" ; {len(x['erreurs'])} erreurs" if x["erreurs"] else "")
        )
    a = e.get("automatisations")
    if isinstance(a, dict) and "erreur" not in a:
        out.append(
            f"\nAutomatisations : {'allumées' if a['allumees'] else 'coupées'} (veilleur.automatisations) ; "
            f"{a['actives']}/{a['total']} actives"
        )
    j = e.get("journal_garde")
    if isinstance(j, dict) and "erreur" not in j:
        chaine = "chaîne intacte" if j["intacte"] else f"CHAÎNE ROMPUE à la ligne {j['rupture']} : {j['raison']}"
        out.append(
            f"\nJournal de la garde : {'allumé' if j['actif'] else 'coupé'} (securite.journal_chaine) ; "
            f"{j['lignes']} lignes, {chaine}"
        )
    return "\n".join(out).lstrip("\n")


# ── verifier ─────────────────────────────────────────────────────────────────────────────────────────────────────────


def etapes_verification(lies: bool = False) -> list[tuple[list[str], Path]]:
    etapes = [(["make", "verifier"], CORE), ([str(PYTHON), "-m", "jarvis_core.tests", "phase0"], CORE)]
    if lies:
        etapes.append(([str(PYTHON), "-m", "jarvis_core.tests", "--lies"], CORE))
    return etapes


def verifier(lies: bool = False, lancer: Lanceur = _lancer) -> int:
    """Chaque étape tourne, même après un échec : le bilan dit tout. Code 0 seulement si tout passe."""
    bilan = []
    for argv, cwd in etapes_verification(lies):
        print(f"\n==> {' '.join(argv[-3:] if argv[0] == str(PYTHON) else argv)}", flush=True)
        bilan.append((" ".join(argv[1:] if argv[0] == str(PYTHON) else argv), lancer(argv, cwd)))
    print("\nBilan")
    for nom, code in bilan:
        print(f"  {'vert ' if code == 0 else 'ROUGE'}  {nom}")
    return 0 if all(code == 0 for _, code in bilan) else 1


# ── config ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def _valider_modules(table: Any) -> list[str]:
    from jarvis_core.socle.registre import modules as M

    if not isinstance(table, dict):
        return ["[modules] doit être une table"]
    erreurs = []
    for cle, v in table.items():
        if not isinstance(v, bool):
            erreurs.append(f"modules.{cle} : true ou false attendu")
        elif M.module(cle) is None:
            erreurs.append(f"modules.{cle} : module inconnu du registre")
        elif not v and M.essentiel(cle):
            erreurs.append(f"modules.{cle} : essentiel, ne se coupe pas ({M.essentiel(cle)})")
    return erreurs


def _valider_experts(contenu: object) -> list[str]:
    """`[experts]` : un booléen par expert connu de la bibliothèque (agents/experts)."""
    from jarvis_core.agents import chargeur

    if not isinstance(contenu, dict):
        return ["[experts] : une table attendue (un booléen par expert)"]
    connus = chargeur.charger().experts
    erreurs = []
    for cle, v in contenu.items():
        if not isinstance(v, bool):
            erreurs.append(f"experts.{cle} : true ou false attendu")
        elif cle not in connus:
            erreurs.append(f"experts.{cle} : expert inconnu (agents/experts)")
    return erreurs


def _valider_personas(contenu: object) -> list[str]:
    """`[personas]` : un booléen par persona connu (core/data/personas, personas.json). Pas les experts."""
    from jarvis_core.modules.famille.personas import personas as P

    if not isinstance(contenu, dict):
        return ["[personas] : une table attendue (un booléen par persona)"]
    connus = P.personas(tous=True)
    erreurs = []
    for cle, v in contenu.items():
        if not isinstance(v, bool):
            erreurs.append(f"personas.{cle} : true ou false attendu")
        elif cle not in connus:
            erreurs.append(f"personas.{cle} : persona inconnu (core/data/personas)")
    return erreurs


def _valider_greffons(contenu: object) -> list[str]:
    """`[greffons]` : un booléen par greffon (présent = installé, valeur = allumé), au nom bien formé."""
    import re

    from jarvis_core.socle.config import config

    if not isinstance(contenu, dict):
        return ["[greffons] : une table attendue (un booléen par greffon)"]
    erreurs = []
    for cle, v in contenu.items():
        if not isinstance(v, bool):
            erreurs.append(f"greffons.{cle} : true ou false attendu")
        elif not re.fullmatch(config._ID_GREFFON, str(cle)):
            erreurs.append(f"greffons.{cle} : nom invalide (minuscules, chiffres et tirets)")
    return erreurs


def _valider_reseaux_mcp(contenu: Any) -> list[str]:
    from jarvis_core.connexions.mcp import adresses

    brut = contenu.get("reseaux_permis", []) if isinstance(contenu, dict) else []
    if not isinstance(brut, list):
        return ['mcp : reseaux_permis attend une liste (ex. ["192.168.1.0/24"])']
    return [f"mcp : {e}" for e in adresses.reseaux(str(x) for x in brut)[1]]


def valider_fichier(chemin: Path) -> list[str]:
    """Les erreurs de jarvis.toml, une phrase chacune (liste vide : conforme au schéma). Rien n'est écrit."""
    import tomllib

    from jarvis_core.connexions.mcp import client as mcp
    from jarvis_core.socle.config import config

    try:
        data = tomllib.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [f"{chemin} : absent (les défauts et l'environnement s'appliquent)"]
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [f"{chemin} : illisible ({exc})"]
    erreurs: list[str] = []
    for sec, contenu in data.items():
        if sec == config.MODULES:
            erreurs += _valider_modules(contenu)
        elif sec == config.EXPERTS:
            erreurs += _valider_experts(contenu)
        elif sec == config.PERSONAS:
            erreurs += _valider_personas(contenu)
        elif sec == config.GREFFONS:
            erreurs += _valider_greffons(contenu)
        elif sec == config.MCP:
            tables = contenu.get("serveur", []) if isinstance(contenu, dict) else []
            erreurs += [f"mcp : {e}" for e in mcp.declares([t for t in tables if isinstance(t, dict)])[1]]
            erreurs += _valider_reseaux_mcp(contenu)
        elif config.section(sec) is None or not isinstance(contenu, dict):
            erreurs.append(f"[{sec}] : section inconnue du schéma")
        else:
            for cle, brut in contenu.items():
                r = config.reglage(f"{sec}.{cle}")
                if r is None:
                    erreurs.append(f"{sec}.{cle} : réglage inconnu du schéma")
                    continue
                try:
                    config.normaliser(r, brut, strict=True)
                except config.Invalide as exc:
                    erreurs.append(f"{sec}.{cle} : {exc}")
    return erreurs


def commande_config(a: argparse.Namespace) -> int:
    from jarvis_core.socle.config import config

    action = a.action or "montrer"
    if action == "montrer":
        return config.main(["montrer"])
    if action == "valider":
        chemin = Path(a.args[0]).expanduser() if a.args else config.chemin()
        erreurs = valider_fichier(chemin)
        print(f"{chemin} : " + ("conforme au schéma" if not erreurs else f"{len(erreurs)} erreur(s)"))
        for e in erreurs:
            print(f"  - {e}")
        return 1 if erreurs else 0
    if not a.args or config.reglage(a.args[0]) is None:
        print("réglage inconnu : jarvis config get|set <section.cle> (voir jarvis config)", file=sys.stderr)
        return 2
    r = config.reglage(a.args[0])
    assert r is not None
    if action == "get":
        print(f"{r.id} = {config.montrer_valeur(r, config.get(r.id))}  ({config.source(r.id)} ; variable {r.env})")
        return 0
    if len(a.args) != 2:
        print("usage : jarvis config set <section.cle> <valeur>", file=sys.stderr)
        return 2
    _, refus = config.set(r.section, {r.cle: a.args[1]}, source="commande jarvis", interface=True)
    if refus:
        print(f"{r.id} : refusé ({'; '.join(refus.values())})", file=sys.stderr)
        return 1
    print(
        f"{r.id} = {config.montrer_valeur(r, config.get(r.id))}"
        + ("  (pris en compte au prochain démarrage du Core)" if r.redemarrage else "")
    )
    return 0


# ── init ─────────────────────────────────────────────────────────────────────────────────────────────────────────────


def init(racine: Path | None = None, creer: bool = False) -> list[tuple[Path, str]]:
    """[(dossier, « existe » | « à créer » | « créé »)]. À blanc par défaut ; un dossier existant n'est jamais touché."""
    base = racine or Path.home()
    sortie = []
    for rel, _ in DOSSIERS:
        d = base / rel
        if d.is_dir():
            sortie.append((d, "existe"))
        elif creer:
            d.mkdir(mode=0o700, parents=True, exist_ok=True)
            sortie.append((d, "créé"))
        else:
            sortie.append((d, "à créer"))
    return sortie


# ── run ──────────────────────────────────────────────────────────────────────────────────────────────────────────────


def service_core_actif(systemctl: Systemctl = _systemctl) -> bool:
    b = _blocs_show(systemctl(["show", "--property=Id,ActiveState", SERVICE_CORE])).get(SERVICE_CORE, {})
    return b.get("ActiveState") in ("active", "activating", "reloading")


def _demarrer_core() -> None:
    from jarvis_core import run

    run()


def lancer_core(
    force: bool = False, systemctl: Systemctl = _systemctl, demarrer: Callable[[], None] = _demarrer_core
) -> int:
    """Le Core au premier plan (Ctrl+C l'arrête). Refusé si le service tourne : deux Cores se disputeraient le micro
    et les ports."""
    if service_core_actif(systemctl) and not force:
        print(
            "jarvis-core tourne déjà (systemctl --user status jarvis-core) : un second Core se disputerait le micro "
            "et les ports. L'arrêter d'abord, au repos, ou --force.",
            file=sys.stderr,
        )
        return 1
    demarrer()
    return 0


# ── mcp ──────────────────────────────────────────────────────────────────────────────────────────────────────────────


def mcp_connecter(nom: str, ouvrir: Callable[[str], Any] | None = None) -> int:
    """`jarvis mcp connecter <nom>` : l'OAuth d'un serveur http déclaré dans jarvis.toml ; le jeton va au trousseau."""
    from jarvis_core.connexions.mcp import client, oauth

    serveurs, _ = client.declares()
    s = next((x for x in serveurs if x.nom == nom), None)
    if s is None:
        print(
            f"« {nom} » n'est pas déclaré dans jarvis.toml : recopiez d'abord son bloc [[mcp.serveur]].",
            file=sys.stderr,
        )
        return 1
    if s.transport != client.HTTP or s.auth != client.BEARER:
        print(f"« {nom} » : l'OAuth ne vaut que pour un serveur http (auth bearer).", file=sys.stderr)
        return 1
    try:
        r = oauth.connecter(s.nom, s.url, ouvrir=ouvrir)
    except oauth.ErreurOAuth as exc:
        print(f"Connexion de « {nom} » impossible : {exc}", file=sys.stderr)
        return 1
    print(f"« {nom} » connecté par OAuth ({r['emetteur']}) ; jeton rangé dans le trousseau : {oauth.nom_secret(nom)}.")
    return 0


def module_recharger(module_id: str) -> int:
    """`jarvis module recharger <id>` : le Core recharge le module au tour suivant (sans redémarrer)."""
    from jarvis_core.socle.registre import chargeur

    if raison := chargeur.demander(module_id):
        print(raison, file=sys.stderr)
        return 1
    print(f"Demande déposée : « {module_id} » sera rechargé au prochain tour de Jarvis.")
    return 0


# ── Entrée ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def analyseur() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jarvis", description="Installer, vérifier et faire tourner Jarvis.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("etat", help="l'état de Jarvis, en lecture seule (rien ne démarre)")
    e.add_argument("--json", action="store_true")
    v = sub.add_parser("verifier", help="make verifier, puis phase0")
    v.add_argument("--lies", action="store_true", help="aussi les tests liés aux fichiers modifiés")
    c = sub.add_parser("config", help="montrer, valider, get, set (jarvis.toml)")
    c.add_argument("action", nargs="?", choices=("montrer", "valider", "get", "set"))
    c.add_argument("args", nargs="*")
    i = sub.add_parser("init", help="les dossiers de données manquants (à blanc par défaut)")
    i.add_argument("--creer", action="store_true", help="les créer vraiment")
    sub.add_parser("installer", help="unités, raccourcis, commandes (à blanc par défaut)", add_help=False)
    sub.add_parser("banc", help="enregistrer les prises du mot de réveil et le bruit (Jarvis arrêté)", add_help=False)
    sub.add_parser("examen", help="de vraies questions à Jarvis, outils remplacés par des doublures (avant de changer ses consignes)", add_help=False)
    sub.add_parser("harmonie", help="le Core, l'interface et Omarchy se parlent-ils encore ? (lecture seule)", add_help=False)
    sub.add_parser("mesures", help="durée, coût et réussite des tours (lecture des journaux)", add_help=False)
    m = sub.add_parser("mcp", help="serveurs MCP extérieurs : connecter <nom> (OAuth, le navigateur s'ouvre)")
    m.add_argument("action", choices=("connecter",))
    m.add_argument("nom")
    mo = sub.add_parser("module", help="recharger <id> : relire un module sans redémarrer (pris au tour suivant)")
    mo.add_argument("action", choices=("recharger",))
    mo.add_argument("id")
    r = sub.add_parser("run", help="le Core au premier plan")
    r.add_argument("--force", action="store_true", help="même si le service jarvis-core tourne")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["installer"]:
        from jarvis_core import installation

        return installation.main(argv[1:])
    if argv[:1] == ["examen"]:
        from jarvis_core.mesure import examen

        return examen.main(argv[1:])
    if argv[:1] == ["harmonie"]:
        from jarvis_core.mesure import harmonie

        return harmonie.main(argv[1:])
    if argv[:1] == ["mesures"]:
        from jarvis_core.mesure import rapport

        return rapport.main(argv[1:])
    if argv[:1] == ["banc"]:
        from jarvis_core.boucle import banc_enregistrer

        return banc_enregistrer.main(argv[1:])
    a = analyseur().parse_args(argv)
    if a.cmd == "run":
        return lancer_core(a.force)
    _taire_journal()
    if a.cmd == "verifier":
        return verifier(a.lies)
    if a.cmd == "init":
        for d, statut in init(creer=a.creer):
            print(f"  {statut:<8} {d}")
        if not a.creer:
            print("(à blanc : jarvis init --creer pour les créer)")
        return 0
    preparer_config()
    if a.cmd == "module":
        return module_recharger(a.id)
    if a.cmd == "mcp":
        return mcp_connecter(a.nom)
    if a.cmd == "config":
        return commande_config(a)
    etat = collecter()
    print(json.dumps(etat, ensure_ascii=False, indent=1, default=str) if a.json else afficher(etat))
    return 0


if __name__ == "__main__":
    sys.exit(main())
