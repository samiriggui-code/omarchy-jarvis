"""La forge (cahier des charges §5.4, niveau 2) : Claude écrit un module d'outils, le bac à sable le teste, le
propriétaire le signe (voix + visage), le registre le charge.

Un module candidat est un dossier `~/.local/share/jarvis/forge/<nom>/` (`JARVIS_FORGE_DIR` pour les tests) :
  - `manifeste.json` : destination, module, titre, mission, outils (nom + risque), risque demandé, dépendances pip ;
  - `outils.py`      : les fonctions `@tool` du SDK (claude_agent_sdk) ;
  - `tests.py`       : des tests pytest (`def test_…`), lancés dans le bac à sable SANS réseau ;
  - `SKILL.md`       : le mode d'emploi, ajouté à la description de chaque outil quand le module est chargé ;
  - `etat.json`      : écrit par la forge seule (statut, niveau, rapport du bac à sable, empreinte, signature).

Le parcours :
  1. `proposer(nom, fichiers)` vérifie le manifeste (destination connue, noms d'outils sans collision avec les outils de
     Jarvis ni d'un autre module forgé, outils déclarés = outils écrits), refuse tout risque autre que « lecture » pour
     un module neuf (il ne monte que par `monter`), filtre le code d'un module en lecture (pas de sous-processus, pas
     d'écriture de fichier), puis lance `tests.py` dans le bac à sable Docker (`sandbox_tools.sandbox_test`) et rend
     le rapport. L'empreinte (sha256) des fichiers testés est gardée avec le rapport.
  2. `signer(nom)` exige le rapport VERT pour ces fichiers-là (empreinte identique), PUIS `critique.exiger(
     "forge_signer", …)` : visage du propriétaire reconnu, son accord à voix haute, jamais à distance.
  3. `charger_signes()` rend les outils des modules signés dont les fichiers n'ont pas bougé depuis la signature, et
     seulement ceux dont le risque ne dépasse pas le niveau accordé. `omarchy_tools` les ajoute au serveur différé
     derrière `JARVIS_FORGE=1` (désactivé par défaut), sans toucher au socle. « À chaud » : sans redémarrer le Core,
     à la prochaine session du cerveau (les serveurs MCP sont construits à chaque session).
  4. `monter(nom, "action")` : décision du propriétaire, même garde-fou critique. Un module ne devient jamais critique
     par la forge (un outil critique a besoin de garde-fous dans le code, relus par un humain).
  5. `retirer(nom)` : le module n'est plus chargé (ses fichiers restent, rien n'est supprimé) ; il redescend en lecture.
Chaque proposition, signature, montée et retrait est une décision notée dans la mémoire (`memory_feed.remember`).

Limites (dites telles quelles) : le filtre du code est un tamis, pas une preuve ; la vraie barrière est le bac à sable,
la relecture du propriétaire et le niveau accordé. `etat.json` est dans le dossier de l'utilisateur : un processus
qui écrit comme lui (une session Claude Code lancée par l'atelier) pourrait le réécrire — c'est pourquoi le Core ne
charge rien sans `JARVIS_FORGE=1`, revérifie l'empreinte à chaque chargement, et que chaque signature est aussi notée
dans le journal des décisions.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from jarvis_core.socle.securite import critique

logger = logging.getLogger("jarvis.brain.forge")

FICHIERS = ("manifeste.json", "outils.py", "tests.py", "SKILL.md")
ALIAS = {"manifeste": "manifeste.json", "outils": "outils.py", "tests": "tests.py", "skill": "SKILL.md",
         "SKILL": "SKILL.md"}
LECTURE, ACTION, CRITIQUE = "lecture", "action", "critique"
ORDRE = {LECTURE: 0, ACTION: 1, CRITIQUE: 2}
NIVEAUX_FORGE = (LECTURE, ACTION)           # la forge n'accorde jamais « critique »
# Destinations de Mark 1 (§5.2) qui n'ont pas encore de module dans le registre : un module forgé peut y aller.
DESTINATIONS_MARK1 = {"securite": "Sécurité", "atelier": "Atelier", "reseau": "Réseau", "vehicules": "Véhicules"}
NOM_RE = re.compile(r"^[a-z][a-z0-9_]{2,39}$")
DEP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-\[\],]*([<>=!~]=?[A-Za-z0-9_.*+\-]+)?$")
# Outils intégrés du moteur (Agent SDK / Claude Code) : un module forgé ne prend pas leur nom.
INTEGRES = {"WebSearch", "WebFetch", "Skill", "ToolSearch", "Read", "Write", "Edit", "Bash", "Glob", "Grep", "Task", "Agent"}

# Tamis du code d'un module en LECTURE : ce qu'il n'a aucune raison d'utiliser.
IMPORTS_INTERDITS = {"subprocess", "ctypes", "pty", "multiprocessing", "pexpect", "paramiko", "shutil"}
APPELS_INTERDITS = {"system", "popen", "remove", "unlink", "rmdir", "removedirs", "rmtree", "rename", "replace",
                    "write_text", "write_bytes", "chmod", "chown", "kill", "eval", "exec", "compile", "__import__",
                    "execv", "execve", "execvp", "spawnv", "fork", "symlink", "mkfifo", "truncate"}

# Dans le bac à sable : le SDK n'est pas installé (pas de réseau pour les tests, et rien à faire tourner) ; une doublure
# de `tool` / `SdkMcpTool` suffit aux tests (ils appellent `outil.handler(args)`).
CONFTEST = '''"""Écrit par la forge de Jarvis : doublure de claude_agent_sdk si le SDK n'est pas installé."""
import sys
import types

try:
    import claude_agent_sdk  # noqa: F401
except ImportError:
    _m = types.ModuleType("claude_agent_sdk")

    class SdkMcpTool:
        def __init__(self, name, description, input_schema, handler, annotations=None):
            self.name, self.description, self.input_schema = name, description, input_schema
            self.handler, self.annotations = handler, annotations

    def tool(name, description, input_schema, annotations=None):
        def deco(fn):
            return SdkMcpTool(name, description, input_schema, fn, annotations)
        return deco

    _m.SdkMcpTool, _m.tool = SdkMcpTool, tool
    sys.modules["claude_agent_sdk"] = _m
'''
PYTEST_INI = "[pytest]\npython_files = tests.py\naddopts = -p no:cacheprovider\n"

Executeur = Callable[[Path, str], Awaitable[dict[str, Any]]]


# ── Les chemins et l'état ────────────────────────────────────────────────────────────────────────────────────────────
def racine() -> Path:
    return Path(os.environ.get("JARVIS_FORGE_DIR") or Path.home() / ".local/share/jarvis/forge")


def dossier(nom: str) -> Path:
    return racine() / nom


def active() -> bool:
    """Les modules signés sont-ils chargés dans le cerveau ? (`JARVIS_FORGE=1` ; désactivé par défaut.)"""
    return os.environ.get("JARVIS_FORGE", "0").strip() == "1"


def lire_etat(nom: str) -> dict[str, Any] | None:
    try:
        return json.loads((dossier(nom) / "etat.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _ecrire_etat(nom: str, etat: dict[str, Any]) -> None:
    f = dossier(nom) / "etat.json"
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(etat, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def empreinte(nom: str) -> str:
    """sha256 des quatre fichiers du module (nom + contenu), dans l'ordre de FICHIERS. Vide si un fichier manque."""
    h = hashlib.sha256()
    for f in FICHIERS:
        p = dossier(nom) / f
        if not p.is_file():
            return ""
        h.update(f.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def modules_forges() -> list[str]:
    r = racine()
    return sorted(d.name for d in r.iterdir() if d.is_dir() and (d / "manifeste.json").is_file()) if r.is_dir() else []


def _tracer(texte: str) -> None:
    """Une décision dans la mémoire (aile « decisions » du palais, secrets masqués par memory_feed)."""
    try:
        from . import memory_feed

        # L'heure à la seconde en tête : deux gestes de la même minute ne s'écrasent pas (le fichier est nommé d'après
        # la minute et le début du texte).
        memory_feed.remember("décision", f"{texte.split(' : ', 1)[0]} ({time.strftime('%H:%M:%S')}) : "
                                         f"{texte.split(' : ', 1)[-1]}", "jarvis")
    except Exception as exc:  # noqa: BLE001 — la trace ne fait jamais échouer la forge
        logger.warning("forge : trace en mémoire impossible : %s", exc)


def _historique(etat: dict[str, Any], quoi: str) -> None:
    etat.setdefault("historique", []).append({"quand": time.strftime("%Y-%m-%d %H:%M:%S"), "quoi": quoi})


# ── La vérification ──────────────────────────────────────────────────────────────────────────────────────────────────
def _destinations() -> dict[str, str]:
    from jarvis_core.socle.registre.modules import DESTINATIONS

    return {**DESTINATIONS, **DESTINATIONS_MARK1}


def _noms_pris(sauf: str = "") -> dict[str, str]:
    """Nom d'outil → propriétaire (« Jarvis » ou « forge:<module> ») : les noms déjà pris."""
    from jarvis_core.socle.registre.modules import modules as _modules

    from .omarchy_tools import TOOLS

    # Les outils d'un module coupé (non chargés) gardent leur nom : lus dans les manifestes du registre.
    pris = {t.name: "Jarvis" for t in TOOLS} | {o.nom: "Jarvis" for m in _modules() for o in m.outils} | \
        {n: "moteur" for n in INTEGRES}
    for m in modules_forges():
        if m == sauf:
            continue
        try:
            man = json.loads((dossier(m) / "manifeste.json").read_text(encoding="utf-8"))
            for o in _outils_manifeste(man):
                pris.setdefault(o["nom"], f"forge:{m}")
        except (OSError, ValueError):
            continue
    return pris


def _outils_manifeste(man: dict[str, Any]) -> list[dict[str, str]]:
    out = []
    for o in man.get("outils") or []:
        if isinstance(o, str):
            out.append({"nom": o, "risque": str(man.get("risque") or LECTURE)})
        elif isinstance(o, dict):
            out.append({"nom": str(o.get("nom") or ""), "risque": str(o.get("risque") or man.get("risque") or LECTURE)})
    return out


def _outils_ecrits(source: str) -> list[str]:
    """Les noms des outils déclarés par `@tool("nom", …)` dans outils.py (lecture du code, sans l'exécuter)."""
    noms = []
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in n.decorator_list:
                if (isinstance(d, ast.Call) and getattr(d.func, "id", getattr(d.func, "attr", "")) == "tool" and d.args
                        and isinstance(d.args[0], ast.Constant) and isinstance(d.args[0].value, str)):
                    noms.append(d.args[0].value)
    return noms


def tamis(source: str) -> list[str]:
    """Ce qu'un module en LECTURE n'a pas le droit d'écrire (filtre statique, pas une preuve)."""
    trouve: list[str] = []
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Import):
            trouve += [f"import {a.name}" for a in n.names if a.name.split(".")[0] in IMPORTS_INTERDITS]
        elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] in IMPORTS_INTERDITS:
            trouve.append(f"from {n.module} import …")
        elif isinstance(n, ast.Call):
            f = n.func
            nom = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if nom in APPELS_INTERDITS:
                trouve.append(f"appel {nom}()")
            if nom == "open" and any(isinstance(a, ast.Constant) and isinstance(a.value, str) and set(a.value) & set("wax+")
                                     for a in list(n.args[1:2]) + [k.value for k in n.keywords if k.arg == "mode"]):
                trouve.append("open() en écriture")
    return sorted(set(trouve))


def _a_des_tests(source: str) -> bool:
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")
               for n in ast.walk(ast.parse(source)))


def _normaliser(fichiers: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (fichiers or {}).items():
        k = ALIAS.get(k, k)
        if k == "manifeste.json" and isinstance(v, dict):
            v = json.dumps(v, ensure_ascii=False, indent=1)
        out[k] = str(v)
    return out


def verifier(nom: str, fichiers: dict[str, Any], *, niveau: str = LECTURE) -> tuple[list[str], dict[str, Any]]:
    """(erreurs, manifeste) — sans rien écrire ni exécuter. `niveau` = le plafond accordé au module (lecture s'il est neuf)."""
    errs: list[str] = []
    if not NOM_RE.match(nom or ""):
        return [f"nom de module invalide « {nom} » (minuscules, chiffres, _ ; 3 à 40 caractères)"], {}
    f = _normaliser(fichiers)
    manque = [x for x in FICHIERS if not f.get(x, "").strip()]
    if manque:
        errs.append("fichiers manquants : " + ", ".join(manque))
    if extra := sorted(set(f) - set(FICHIERS)):
        errs.append("fichiers non prévus : " + ", ".join(extra) + " (seulement " + ", ".join(FICHIERS) + ")")
    if manque:
        return errs, {}
    try:
        man = json.loads(f["manifeste.json"])
        assert isinstance(man, dict)
    except (ValueError, AssertionError):
        return errs + ["manifeste.json n'est pas un objet JSON"], {}

    dests = _destinations()
    if man.get("destination") not in dests:
        errs.append(f"destination inconnue « {man.get('destination')} » (connues : {', '.join(dests)})")
    from jarvis_core.socle.registre.modules import modules as registre

    mod = str(man.get("module") or nom)
    if mod in {m.module for m in registre()}:
        errs.append(f"le module « {mod} » existe déjà dans le registre de Jarvis")
    if not str(man.get("mission") or "").strip():
        errs.append("mission vide : une phrase qui dit à quoi sert le module")
    demande = str(man.get("risque") or LECTURE)
    outils = _outils_manifeste(man)
    if not outils:
        errs.append("aucun outil déclaré dans le manifeste")
    pris = _noms_pris(sauf=nom)
    for o in outils:
        if not NOM_RE.match(o["nom"]):
            errs.append(f"nom d'outil invalide « {o['nom']} »")
        elif o["nom"] in pris:
            errs.append(f"l'outil « {o['nom']} » existe déjà ({pris[o['nom']]})")
        if o["risque"] not in ORDRE:
            errs.append(f"{o['nom']} : risque inconnu « {o['risque']} »")
    risques = [demande] + [o["risque"] for o in outils]
    if any(r == CRITIQUE for r in risques):
        errs.append("la forge ne fait pas d'outil critique : ses garde-fous doivent être écrits et relus à la main (§5.3)")
    elif any(ORDRE.get(r, 9) > ORDRE[niveau] for r in risques):
        errs.append(f"risque demandé au-dessus du niveau accordé ({niveau}) : un module neuf démarre en LECTURE SEULE, "
                    "il ne monte que sur décision du propriétaire (forge monter)" if niveau == LECTURE else
                    f"risque demandé au-dessus du niveau accordé ({niveau})")
    deps = man.get("dependances") or []
    if not isinstance(deps, list) or not all(isinstance(d, str) and DEP_RE.match(d) for d in deps):
        errs.append("dependances : une liste de paquets pip (« requests », « tzdata>=2024.1 »)")
    try:
        ecrits = _outils_ecrits(f["outils.py"])
    except SyntaxError as exc:
        errs.append(f"outils.py ne se lit pas : {exc}")
        ecrits = None
    if ecrits is not None:
        if sorted(ecrits) != sorted(o["nom"] for o in outils):
            errs.append(f"outils écrits {sorted(ecrits)} ≠ outils du manifeste {sorted(o['nom'] for o in outils)}")
        if all(r == LECTURE for r in risques) and (motifs := tamis(f["outils.py"])):
            errs.append("module en lecture qui agit : " + ", ".join(motifs))
    try:
        if not _a_des_tests(f["tests.py"]):
            errs.append("tests.py n'a aucun test (def test_…)")
    except SyntaxError as exc:
        errs.append(f"tests.py ne se lit pas : {exc}")
    return errs, man


# ── Le bac à sable ───────────────────────────────────────────────────────────────────────────────────────────────────
def preparer_bac(nom: str, man: dict[str, Any]) -> Path:
    """Le dossier présenté au bac à sable : outils.py, tests.py, la doublure du SDK, pytest.ini, requirements.txt."""
    d = Path(tempfile.mkdtemp(prefix=f"jarvis-forge-{nom}-"))
    for f in ("outils.py", "tests.py"):
        shutil.copy2(dossier(nom) / f, d / f)
    (d / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (d / "pytest.ini").write_text(PYTEST_INI, encoding="utf-8")
    (d / "requirements.txt").write_text("".join(f"{x}\n" for x in man.get("dependances") or []), encoding="utf-8")
    os.chmod(d, 0o755)                         # lisible par le conteneur (monté en lecture seule)
    return d


async def _bac_reel(d: Path, nom: str) -> dict[str, Any]:
    from jarvis_core.modules.dev.sessions.sandbox_tools import sandbox_test

    if not shutil.which("docker"):
        return {"ok": False, "verdict": "bac à sable indisponible : Docker n'est pas installé"}
    return await sandbox_test(d, f"forge-{nom}")


# ── Les gestes ───────────────────────────────────────────────────────────────────────────────────────────────────────
async def proposer(nom: str, fichiers: dict[str, Any], *, executer: Executeur | None = None) -> dict[str, Any]:
    """Écrit le module candidat, le vérifie, le teste dans le bac à sable. Rend {ok, statut, erreurs, rapport, …}."""
    ancien = lire_etat(nom) or {}
    niveau = ancien.get("niveau", LECTURE) if ancien.get("statut") != "retire" else LECTURE
    errs, man = verifier(nom, fichiers, niveau=niveau)
    if errs:
        _tracer(f"Forge : proposition du module « {nom} » refusée avant le bac à sable — " + " ; ".join(errs))
        return {"ok": False, "statut": "refuse", "erreurs": errs}
    d = dossier(nom)
    d.mkdir(parents=True, exist_ok=True)
    for f, contenu in _normaliser(fichiers).items():
        (d / f).write_text(contenu, encoding="utf-8")
    emp = empreinte(nom)
    bac = preparer_bac(nom, man)
    try:
        rapport = await (executer or _bac_reel)(bac, nom)
    except Exception as exc:  # noqa: BLE001
        rapport = {"ok": False, "verdict": f"bac à sable en erreur : {exc}"}
    finally:
        shutil.rmtree(bac, ignore_errors=True)
    vert = bool(rapport.get("ok"))
    etat = {**ancien, "nom": nom, "statut": "teste" if vert else "echec", "niveau": niveau, "empreinte": emp,
            "rapport": rapport, "teste_le": time.strftime("%Y-%m-%d %H:%M:%S"), "manifeste": man}
    for k in ("signe_le", "empreinte_signee"):
        etat.pop(k, None)                      # une nouvelle version efface la signature : il faut resigner
    _historique(etat, f"proposé, bac à sable {'vert' if vert else 'rouge'}")
    _ecrire_etat(nom, etat)
    outils = ", ".join(o["nom"] for o in _outils_manifeste(man))
    _tracer(f"Forge : module « {nom} » proposé (destination {man.get('destination')}, outils {outils}, niveau {niveau}). "
            f"Bac à sable : {'VERT' if vert else 'ROUGE'} — {rapport.get('verdict', '')}. Empreinte {emp[:12]}.")
    return {"ok": vert, "statut": etat["statut"], "nom": nom, "niveau": niveau, "outils": outils,
            "empreinte": emp[:12], "rapport": rapport,
            "suite": "présente le module au propriétaire (mission, outils, rapport) ; il le signe de vive voix, face à la "
                     "caméra (forge signer)" if vert else "corrige le module et repropose-le"}


def signer(nom: str) -> dict[str, Any]:
    """Rapport vert pour ces fichiers-là, PUIS voix + visage du propriétaire (critique.exiger). Rien n'est signé sinon."""
    etat = lire_etat(nom)
    if etat is None:
        return {"ok": False, "message": f"aucun module forgé « {nom} »"}
    if etat.get("statut") == "signe" and etat.get("empreinte_signee") == empreinte(nom):
        return {"ok": True, "message": f"« {nom} » est déjà signé"}
    if etat.get("statut") != "teste" or not (etat.get("rapport") or {}).get("ok"):
        return {"ok": False, "message": f"pas de signature sans rapport vert du bac à sable (statut : {etat.get('statut')})"}
    emp = empreinte(nom)
    if emp != etat.get("empreinte"):
        return {"ok": False, "message": "les fichiers ont changé depuis le passage au bac à sable : repropose le module"}
    if refus := critique.exiger("forge_signer", nom, emp[:16], what=f"la signature du module forgé « {nom} »"):
        return {"ok": False, "message": refus, "attente": True}
    etat.update(statut="signe", signe_le=time.strftime("%Y-%m-%d %H:%M:%S"), empreinte_signee=emp)
    _historique(etat, f"signé par le propriétaire (voix + visage), niveau {etat.get('niveau', LECTURE)}")
    _ecrire_etat(nom, etat)
    _tracer(f"Forge : le propriétaire a signé le module « {nom} » (voix + visage), niveau {etat.get('niveau', LECTURE)}, "
            f"empreinte {emp[:12]}.")
    return {"ok": True, "message": f"« {nom} » signé ; chargé à la prochaine session si JARVIS_FORGE=1",
            "niveau": etat.get("niveau", LECTURE)}


def monter(nom: str, niveau: str) -> dict[str, Any]:
    """lecture → action, sur décision du propriétaire (voix + visage). Jamais critique par la forge."""
    etat = lire_etat(nom)
    if etat is None:
        return {"ok": False, "message": f"aucun module forgé « {nom} »"}
    if niveau not in NIVEAUX_FORGE:
        return {"ok": False, "message": f"niveau « {niveau} » refusé : la forge n'accorde que {', '.join(NIVEAUX_FORGE)}"}
    if etat.get("statut") != "signe":
        return {"ok": False, "message": "seul un module signé peut monter de niveau"}
    if ORDRE[niveau] <= ORDRE[etat.get("niveau", LECTURE)]:
        return {"ok": True, "message": f"« {nom} » est déjà au niveau {etat.get('niveau')}"}
    if refus := critique.exiger("forge_monter", nom, niveau, what=f"la montée du module forgé « {nom} » au niveau {niveau}"):
        return {"ok": False, "message": refus, "attente": True}
    avant = etat.get("niveau", LECTURE)
    etat["niveau"] = niveau
    _historique(etat, f"monté de {avant} à {niveau} par le propriétaire (voix + visage)")
    _ecrire_etat(nom, etat)
    _tracer(f"Forge : le propriétaire a monté le module « {nom} » de {avant} à {niveau}. Ses outils d'action devront être "
            "reproposés, testés et signés à nouveau.")
    return {"ok": True, "message": f"« {nom} » peut désormais recevoir des outils d'action : repropose-les, puis signature"}


def retirer(nom: str, pourquoi: str = "") -> dict[str, Any]:
    """Le module n'est plus chargé ; ses fichiers restent (rien n'est supprimé). Retour au niveau lecture."""
    etat = lire_etat(nom)
    if etat is None:
        return {"ok": False, "message": f"aucun module forgé « {nom} »"}
    etat.update(statut="retire", niveau=LECTURE)
    etat.pop("empreinte_signee", None)
    _historique(etat, "retiré" + (f" : {pourquoi}" if pourquoi else ""))
    _ecrire_etat(nom, etat)
    _tracer(f"Forge : module « {nom} » retiré" + (f" ({pourquoi})" if pourquoi else "") + ". Ses fichiers sont gardés.")
    return {"ok": True, "message": f"« {nom} » retiré : plus chargé à la prochaine session"}


# ── Évolution du Core (§5.4, niveau 3) : la demande vocale, témoin pour le superviseur ────────────────────────────────
def dossier_superviseur() -> Path:
    return Path(os.environ.get("JARVIS_SUPERVISEUR_ETAT") or Path.home() / ".local/state/jarvis/superviseur")


def depot() -> Path:
    return Path(os.environ.get("JARVIS_DEPOT") or Path(__file__).resolve().parents[3])


def demander_evolution(branche: str) -> dict[str, Any]:
    """Le propriétaire demande, de vive voix et face à la caméra, que le Core passe sur `branche`. Écrit une DEMANDE
    (témoin) pour `omarchy/bin/jarvis-superviseur` ; ce n'est pas une signature : le superviseur exige encore le
    propriétaire devant un terminal (code retapé + mot de passe sudo pour la clé de signature). Rien ne bascule ici."""
    import subprocess

    if not re.fullmatch(r"[A-Za-z0-9._/\-]{1,100}", branche or "") or branche.startswith("-"):
        return {"ok": False, "message": f"nom de branche refusé : {branche!r}"}
    r = subprocess.run(["git", "-C", str(depot()), "rev-parse", "--verify", f"refs/heads/{branche}^{{commit}}"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return {"ok": False, "message": f"pas de branche {branche} dans {depot()}"}
    commit = r.stdout.strip()
    if refus := critique.exiger("core_evolution", branche, commit[:12],
                                what=f"le passage du Core sur la branche {branche} ({commit[:10]})"):
        return {"ok": False, "message": refus, "attente": True}
    d = dossier_superviseur() / "demandes"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{branche.replace('/', '_')}.json").write_text(json.dumps(
        {"branche": branche, "commit": commit, "quand": time.strftime("%Y-%m-%dT%H:%M:%S"), "voix_visage": True},
        ensure_ascii=False, indent=1), encoding="utf-8")
    _tracer(f"Évolution du Core demandée par le propriétaire (voix + visage) : branche {branche}, commit {commit[:10]}. "
            "Reste la signature devant un terminal (jarvis-superviseur).")
    return {"ok": True, "message": f"demande notée. Dans un terminal, le propriétaire lance : jarvis-superviseur tout "
                                   f"{branche} (bac à sable, signature avec son mot de passe, bascule surveillée 30 s)."}


def etat(nom: str = "") -> dict[str, Any]:
    noms = [nom] if nom else modules_forges()
    out = []
    for n in noms:
        e = lire_etat(n)
        if e is None:
            continue
        emp = empreinte(n)
        out.append({"nom": n, "statut": e.get("statut"), "niveau": e.get("niveau", LECTURE),
                    "outils": [o["nom"] for o in _outils_manifeste(e.get("manifeste") or {})],
                    "bac_a_sable": (e.get("rapport") or {}).get("verdict", ""),
                    "fichiers_modifies_depuis": bool(e.get("empreinte") and emp != e.get("empreinte")),
                    "charge": e.get("statut") == "signe" and e.get("empreinte_signee") == emp and active()})
    return {"forge_active": active(), "dossier": str(racine()), "modules": out}


# ── Le chargement ────────────────────────────────────────────────────────────────────────────────────────────────────
def _importer(nom: str) -> Any:
    spec = importlib.util.spec_from_file_location(f"jarvis_forge_{nom}", dossier(nom) / "outils.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def charger_signes(*, forcer: bool = False) -> list:
    """Les outils (SdkMcpTool) des modules signés, intacts depuis la signature, au niveau accordé.
    Rien si `JARVIS_FORGE` n'est pas à 1 (sauf `forcer`, pour les tests). Un module défaillant est écarté, pas fatal."""
    if not (active() or forcer):
        return []
    from claude_agent_sdk import SdkMcpTool

    from jarvis_core.socle.registre.modules import modules as _modules

    from .omarchy_tools import TOOLS

    pris = {t.name for t in TOOLS} | {o.nom for m in _modules() for o in m.outils} | INTEGRES  # coupés compris
    out: list = []
    for nom in modules_forges():
        e = lire_etat(nom) or {}
        if e.get("statut") != "signe":
            continue
        if e.get("empreinte_signee") != empreinte(nom):
            logger.warning("forge : « %s » modifié depuis sa signature : non chargé", nom)
            continue
        man = e.get("manifeste") or {}
        plafond = ORDRE.get(e.get("niveau", LECTURE), 0)
        permis = {o["nom"] for o in _outils_manifeste(man) if ORDRE.get(o["risque"], 9) <= plafond}
        try:
            mod = _importer(nom)
        except Exception as exc:  # noqa: BLE001
            logger.warning("forge : « %s » ne se charge pas : %s", nom, exc)
            continue
        skill = (dossier(nom) / "SKILL.md").read_text(encoding="utf-8").strip()[:1500]
        for t in vars(mod).values():
            if not isinstance(t, SdkMcpTool) or t.name not in permis or t.name in pris:
                continue
            pris.add(t.name)
            out.append(SdkMcpTool(name=t.name, description=f"{t.description}\n\nModule forgé « {nom} » (signé le "
                                  f"{e.get('signe_le', '?')}). Mode d'emploi :\n{skill}", input_schema=t.input_schema,
                                  handler=t.handler, annotations=t.annotations))
    return out


__all__ = ["demander_evolution", "proposer", "signer", "monter", "retirer", "etat", "charger_signes", "verifier", "tamis", "racine", "active"]
