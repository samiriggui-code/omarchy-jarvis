"""Registre des modules du MCP Jarvis (cahier des charges §5.2, §5.3, §5.5 ; §5.10 étape 5).

Des DONNÉES, pas de magie, rangées depuis le 3/11 dans un MANIFESTE par module :
`core/jarvis_core/modules/<destination>/<module>/module.toml` (voir `modules/README.md`). Ce fichier les lit et n'en
recopie rien. Pour chaque module, sa destination, son identifiant court, son nom, sa mission et ses outils ; pour chaque outil, son niveau de risque (§5.3) et les garde-fous que son code applique AUJOURD'HUI, chacun
avec l'extrait exact du code qui le prouve (`Garde.appel`, cherché par `verifier()` dans le fichier de l'outil).

Le registre DÉCRIT, VÉRIFIE et, depuis le 3/11 (passation §1.3), DÉCIDE : chaque module a un interrupteur
(section `[modules]` de jarvis.toml, `config.py`), actif par défaut ; les modules ESSENTIELS (`ESSENTIELS`) ne se
coupent pas. Un module coupé : ses outils disparaissent des serveurs MCP du cerveau (`omarchy_tools.build_servers`,
la session est reprise avec les nouveaux serveurs au tour suivant), des missions, de l'accès MCP et des commandes
instantanées ; un appel resté en vol répond « module coupé dans les Paramètres ». `decision()` est la SEULE fonction
qui rassemble ce que disent le registre et l'état (coupé, niveau, enfant, distant, canal) ; elle ne remplace aucun
garde-fou : owner_gate, critique, verrou enfant et project_policy restent appliqués dans le code des outils.
Les actions critiques sont gardées dans le code des outils par `socle/securite/critique.py` (garde-fou `critique`).
Le socle (outils toujours chargés) n'est pas recopié : il est lu dans `omarchy_tools.SOCLE`.
Depuis l'étape 6A, le registre CHARGE aussi les modules : `chargeur.py` importe chaque module actif et appelle son
`setup(ctx)` ; un module coupé n'est ni importé ni enregistré.

Niveaux de risque, d'après ce que fait vraiment le code de l'outil (son action la plus forte) :
  - lecture  : consulte et montre ; rien ne change hors de l'interface de Jarvis et de sa voix ;
  - action   : change quelque chose (appareil, fichier, message, processus, fenêtre du PC), avec les garde-fous existants ;
  - critique : au sens §5.3 (production, alimentation d'une machine, porte ou accès physique, réseau ou système en
               root, identités qui ouvrent les actions sensibles). Voix ET visage du propriétaire (`critique`).
Quand c'est ambigu, le niveau le plus prudent est retenu et la raison est dans `note`.

    cd core && .venv/bin/python -m jarvis_core.socle.registre.modules --markdown     # régénère docs/mark1/registre-modules.md
"""
from __future__ import annotations

import inspect
import sys
from dataclasses import dataclass
from pathlib import Path

LECTURE, ACTION, CRITIQUE = "lecture", "action", "critique"
RISQUES = (LECTURE, ACTION, CRITIQUE)

# Garde-fous reconnus : identifiant → ce qu'il garantit (lu dans le code des garde-fous, pas dans les descriptions).
GARDES: dict[str, str] = {
    "owner_gate": "accord explicite dit APRÈS la demande, vérifié par le Core (socle/securite/owner_gate.py) : voix reconnue d'un "
                  "adulte du foyer, ou texte tapé ; jeton à usage unique, 2 minutes",
    "project_policy": "projet protégé (socle/securite/project_policy.py) : phrase « je confirme le déploiement de » suivie du projet, pour ce "
                      "commit, ou diff contrôlé et branche de travail",
    "pwgate": "mot de passe tapé par le propriétaire dans la fenêtre de l'interface (socle/securite/pwgate.py), jamais vu du cerveau",
    "sudo_terminal": "mot de passe sudo tapé par le propriétaire dans un terminal ouvert à l'écran",
    "command_impact": "commande classée (destructive ou non) et journalisée (socle/securite/command_impact.py)",
    "memory_guard": "texte nettoyé avant d'entrer en mémoire : secrets masqués, lignes d'injection retirées (socle/securite/memory_guard.py)",
    "enfant": "refusé si un enfant parle ou pendant un dialogue avec une autre IA (`_child()`, socle/util/_proc.py)",
    "dialogue_ia": "verrouillé pendant un dialogue avec une autre IA (`ai_dialogue.active()`)",
    "critique": "action critique (socle/securite/critique.py) : refusée depuis une session distante ; visage du propriétaire reconnu "
                "à la caméra du Core depuis moins de 60 s (JARVIS_CRITIQUE_VISAGE_S), PUIS accord owner_gate ; "
                "JARVIS_CRITIQUE_VISAGE=0 = accord vocal seul",
    "visage": "visage de la personne reconnu à la caméra (FACE_SUCCESS au bon prénom)",
    "liste_fermee": "seules passent les sous-commandes, commandes ou domaines d'une liste fermée",
    "confirme_modele": "confirmation posée par le modèle lui-même (paramètre), NON vérifiée par le Core",
    "distance": "refusé depuis une session distante (passerelle des sessions Claude), sans visage exigé",
}
VOIX = frozenset({"owner_gate", "project_policy", "critique"})   # garde-fous qui exigent la parole du propriétaire
VISAGE = frozenset({"visage", "critique"})                      # garde-fous qui regardent un visage

_REGISTRE = Path(__file__).resolve().parent
_CORE = _REGISTRE.parents[1]                               # core/jarvis_core
_REPO = _CORE.parent.parent
REGISTRE_MD = _REPO / "docs/mark1/registre-modules.md"


@dataclass(frozen=True)
class Garde:
    id: str                 # clé de GARDES
    appel: str              # extrait EXACT du code qui l'applique (cherché par verifier())
    portee: str = ""        # quand il s'applique (« action restart »…) ; vide = à chaque appel sensible
    fichier: str = ""       # fichier où chercher `appel`, relatif à core/jarvis_core ; vide = le fichier de l'outil


@dataclass(frozen=True)
class Outil:
    nom: str
    risque: str
    garde_fous: tuple[Garde, ...] = ()
    note: str = ""
    canaux: tuple[str, ...] = ()    # permis sur ces canaux seulement (CANAUX) ; vide = pas de limite de canal


@dataclass(frozen=True)
class Besoins:
    """Ce qu'il faut au module pour marcher (étape 2 de la refonte, 3/11) ; `option_*` : ce qui l'améliore seulement."""
    secrets: tuple[str, ...] = ()        # noms de secrets.NOMS
    reglages: tuple[str, ...] = ()       # identifiants de config (« section.cle ») qui ne doivent pas être vides
    commandes: tuple[str, ...] = ()      # logiciels de la machine
    modules: tuple[str, ...] = ()        # autres modules du registre
    option_secrets: tuple[str, ...] = ()
    option_reglages: tuple[str, ...] = ()
    option_commandes: tuple[str, ...] = ()
    lus: tuple[str, ...] = ()            # réglages lus par le code du module (ajustements) : ni requis ni signalés

    @property
    def vide(self) -> bool:
        return not any((self.secrets, self.reglages, self.commandes, self.modules,
                        self.option_secrets, self.option_reglages, self.option_commandes))


@dataclass(frozen=True)
class Module:
    destination: str        # identifiant court de la destination
    module: str             # identifiant court du module
    nom: str                # nom français (celui de docs/mark1/modules-mcp-mark1.md)
    mission: str
    outils: tuple[Outil, ...]
    externes: tuple[str, ...] = ()     # outils d'un autre serveur MCP rangés ici (pas dans TOOLS)
    besoins: Besoins = Besoins()
    sondes: tuple[str, ...] = ()       # test de santé (`socle/registre/modules_sante.py`, liste fermée de sondes)
    decouverte: tuple[str, ...] = ()   # où trouver ses réglages sur le réseau (mDNS, ADB…)
    reglage: str = ""                  # réglage oui/non du schéma (« section.cle ») sans lequel le module est coupé


# ── Le registre : lu dans les manifestes des modules (3/11) ──────────────────────────────────────────────────────────
# Chaque module a son dossier `core/jarvis_core/modules/<destination>/<module>/` et son `module.toml` : c'est la source.
# L'ordre des destinations est celui de `modules/destinations.toml`, celui des modules le champ `ordre`. Un manifeste
# illisible ou mal rangé ne fait pas tomber le Core : le module manque et `verifier()` le dit (`ERREURS_MANIFESTES`).
MANIFESTES = _CORE / "modules"
CLES = {"module": {"id", "destination", "nom", "ordre", "mission", "essentiel", "externes", "reglage"},
        "outil": {"nom", "risque", "note", "garde", "canaux"},
        "garde": {"id", "appel", "portee", "fichier"},
        "besoins": {"secrets", "reglages", "commandes", "modules", "option", "lus"},
        "option": {"secrets", "reglages", "commandes"},
        "sante": {"sondes"},
        "decouverte": {"sources"}}


def _garde(g: dict) -> Garde:
    return Garde(str(g["id"]), str(g["appel"]), str(g.get("portee", "")), str(g.get("fichier", "")))


def _outil(o: dict) -> Outil:
    return Outil(str(o["nom"]), str(o["risque"]), tuple(_garde(g) for g in o.get("garde", ())), str(o.get("note", "")),
                 tuple(str(c) for c in o.get("canaux", ())))


def _besoins(b: dict) -> Besoins:
    t = lambda d, k: tuple(str(x) for x in d.get(k, ()))  # noqa: E731
    o = b.get("option") or {}
    return Besoins(t(b, "secrets"), t(b, "reglages"), t(b, "commandes"), t(b, "modules"),
                   t(o, "secrets"), t(o, "reglages"), t(o, "commandes"), t(b, "lus"))


def charger(racine: Path = MANIFESTES) -> tuple[dict[str, str], tuple[Module, ...], dict[str, str], list[str]]:
    """(destinations, modules, essentiels, erreurs) lus dans les manifestes de `racine`."""
    import tomllib

    erreurs: list[str] = []
    try:
        dests = {str(d["id"]): str(d["nom"]) for d in tomllib.loads(
            (racine / "destinations.toml").read_text(encoding="utf-8")).get("destination", [])}
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError) as exc:
        return {}, (), {}, [f"destinations.toml illisible : {exc}"]
    lus: list[tuple[int, int, Module]] = []
    essentiels: dict[str, str] = {}
    for chemin in sorted(racine.glob("*/*/module.toml")):
        rel = chemin.relative_to(racine).parent
        try:
            t = tomllib.loads(chemin.read_text(encoding="utf-8"))
            m = t["module"]
            mod = Module(str(m["destination"]), str(m["id"]), str(m["nom"]), str(m["mission"]),
                         tuple(_outil(o) for o in t.get("outil", ())), tuple(str(e) for e in m.get("externes", ())),
                         _besoins(t.get("besoins") or {}), tuple(str(x) for x in (t.get("sante") or {}).get("sondes", ())),
                         tuple(str(x) for x in (t.get("decouverte") or {}).get("sources", ())), str(m.get("reglage", "")))
            ordre = int(m.get("ordre", 0))
            inconnues = [f"[{c}]" for c in t if c not in ("module", "outil", "besoins", "sante", "decouverte")] + \
                [f"[{tab}] {c}" for tab in ("besoins", "sante", "decouverte") for c in (t.get(tab) or {}) if c not in CLES[tab]] + \
                [f"[besoins.option] {c}" for c in ((t.get("besoins") or {}).get("option") or {}) if c not in CLES["option"]] + \
                [f"[module] {c}" for c in m if c not in CLES["module"]] + \
                [f"[[outil]] {o.get('nom', '?')}.{c}" for o in t.get("outil", ()) for c in o if c not in CLES["outil"]] + \
                [f"[[outil.garde]] {o.get('nom', '?')}.{c}" for o in t.get("outil", ()) for g in o.get("garde", ())
                 for c in g if c not in CLES["garde"]]
            if inconnues:
                erreurs.append(f"{rel}/module.toml : clés inconnues {', '.join(inconnues)}")
        except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError) as exc:
            erreurs.append(f"{rel}/module.toml illisible : {exc}")
            continue
        if (mod.destination, mod.module) != (rel.parent.name, rel.name):
            erreurs.append(f"{rel}/module.toml : rangé dans {rel}, déclare {mod.destination}/{mod.module}")
            continue
        if mod.destination not in dests:
            erreurs.append(f"{rel}/module.toml : destination « {mod.destination} » absente de destinations.toml")
            continue
        if m.get("essentiel"):
            essentiels[mod.module] = str(m["essentiel"])
        lus.append((list(dests).index(mod.destination), ordre, mod))
    lus.sort(key=lambda x: (x[0], x[1], x[2].module))
    mods = tuple(m for _, _, m in lus)
    return dests, mods, {m.module: essentiels[m.module] for m in mods if m.module in essentiels}, erreurs


DESTINATIONS, _MODULES, ESSENTIELS, ERREURS_MANIFESTES = charger()


# ── Lecture du registre ──────────────────────────────────────────────────────────────────────────────────────────────
def modules() -> tuple[Module, ...]:
    return _MODULES


def _index() -> dict[str, tuple[Module, Outil]]:
    return {o.nom: (m, o) for m in _MODULES for o in m.outils}


def module_de(outil: str) -> Module | None:
    hit = _index().get(outil)
    return hit[0] if hit else None


def fiche(outil: str) -> Outil | None:
    hit = _index().get(outil)
    return hit[1] if hit else None


def outils_de(destination: str) -> list[str]:
    return [o.nom for m in _MODULES if m.destination == destination for o in m.outils]


def risque(outil: str) -> str | None:
    f = fiche(outil)
    return f.risque if f else None


def socle(outil: str) -> bool:
    from jarvis_core.brain.omarchy_tools import SOCLE

    return outil in SOCLE


def voix_et_visage(outil: str) -> tuple[bool, bool]:
    """(un garde-fou vocal existe, un contrôle du visage existe) — quelle que soit leur portée."""
    f = fiche(outil)
    ids = {g.id for g in f.garde_fous} if f else set()
    return bool(ids & VOIX), bool(ids & VISAGE)


def critiques() -> list[Outil]:
    return [o for m in _MODULES for o in m.outils if o.risque == CRITIQUE]


# ── Les interrupteurs (3/11, passation §1.3 ; comme les quatre plugins essentiels de Cindy) ──────────────────────
# Un module ESSENTIEL ne se coupe pas : sans lui, Jarvis ne peut plus s'afficher, parler juste, se rallumer lui-même
# ou se souvenir. La raison (champ `essentiel` de son manifeste, dans ESSENTIELS) est montrée telle quelle dans la
# page Paramètres.
OWNER_GATE = "owner_gate"
NIVEAUX = (LECTURE, ACTION, OWNER_GATE, CRITIQUE)          # du plus faible au plus fort
MESSAGE_COUPE = ("RIEN N'EST FAIT : le module « {nom} » est coupé dans les Paramètres (outil {outil}). Dis-le "
                 "simplement ; on le rallume dans la page Paramètres (Modules), ou à la voix avec l'accord du propriétaire.")
CANAUX = ("voix", "mission", "sessions", "cerveau", "parametres")


def module(module_id: str) -> Module | None:
    return next((m for m in _MODULES if m.module == module_id), None)


def essentiel(module_id: str) -> str:
    """La raison pour laquelle ce module ne se coupe pas, ou « » s'il se coupe."""
    return ESSENTIELS.get(module_id, "")


def reglage_actif(m: Module) -> bool:
    """Le réglage oui/non dont dépend le module (`[module] reglage`, étape 8B), lu comme le code le lit (variable
    d'environnement posée par `config.appliquer`, sinon la valeur par défaut du schéma). Sans réglage : vrai."""
    if not m.reglage:
        return True
    from jarvis_core.socle.config import config
    from jarvis_core.socle.util.env import lire_bool

    r = config.reglage(m.reglage)
    return r is not None and lire_bool(r.env, bool(r.defaut))


def actif(module_id: str) -> bool:
    """L'interrupteur du module (jarvis.toml, `[modules]`). Un essentiel est toujours actif, même écrit « false ».
    Un module qui dépend d'un réglage (`[module] reglage`) est coupé tant que ce réglage est faux."""
    if module_id in ESSENTIELS:
        return True
    m = module(module_id)
    if m is not None and not reglage_actif(m):
        return False
    from jarvis_core.socle.config import config

    try:
        return config.module_actif(module_id)
    except Exception:  # noqa: BLE001 — un fichier illisible ne coupe rien
        return True


def coupes() -> frozenset[str]:
    """Les modules coupés (jamais un essentiel). Une lecture du fichier par appel (mtime), sans plus. Avec ceux dont
    le réglage (`[module] reglage`) est faux."""
    from jarvis_core.socle.config import config

    par_reglage = frozenset(m.module for m in _MODULES if m.module not in ESSENTIELS and not reglage_actif(m))
    try:
        ecrits = config.modules_ecrits()
    except Exception:  # noqa: BLE001
        return par_reglage
    return par_reglage | frozenset(
        m.module for m in _MODULES if m.module not in ESSENTIELS and ecrits.get(m.module, True) is False)


def reglages_du_module(module_id: str) -> tuple[str, ...]:
    """Les réglages (« section.cle » du schéma de config.py) dont le module se sert : requis, optionnels, puis lus."""
    m = module(module_id)
    if m is None:
        return ()
    b = m.besoins
    return tuple(dict.fromkeys(b.reglages + b.option_reglages + b.lus))


def outils_coupes() -> frozenset[str]:
    c = coupes()
    return frozenset(o.nom for m in _MODULES if m.module in c for o in m.outils)


def _mots(portee: str) -> set[str]:
    """Les mots d'une portée ou d'une action, accents retirés : « déplacer » reste un seul mot (« deplacer »).

    Avant le 17/11, le découpage sur [a-z_] coupait les mots accentués (« déplacer » → d, placer ; « Entrée » →
    entr, e) : une portée accentuée ne correspondait jamais, ou à tort.
    """
    import re

    from jarvis_core.socle.util.texte import plier

    sans_accents = plier(portee)
    return set(re.findall(r"[a-z0-9_]+", sans_accents))


def niveau(outil: str, action: str | None = None) -> str:
    """lecture, action, owner_gate (accord vocal d'un adulte exigé par le code) ou critique, pour cette action de
    l'outil quand elle est donnée (portée du garde-fou), sinon pour son action la plus forte."""
    f = fiche(outil)
    if f is None:
        return ACTION                                      # hors registre (module forgé) : prudent
    if f.risque == CRITIQUE:
        return CRITIQUE
    for g in f.garde_fous:
        if g.id in VOIX and (action is None or not g.portee or _mots(action) & _mots(g.portee)):
            return OWNER_GATE
    return f.risque


def _portee_enfant(f: Outil | None) -> str:
    """« toujours », la portée (« new, edit »…) ou « » : quand le code de l'outil refuse à un enfant."""
    if f is None:
        return ""
    g = next((g for g in f.garde_fous if g.id == "enfant"), None)
    return "" if g is None else (g.portee or "toujours")


@dataclass(frozen=True)
class Decision:
    """Ce que disent le registre et l'état pour un appel. `permis` : le registre laisse passer (le code de l'outil
    applique ENSUITE ses propres garde-fous) ; sinon `raison` est la phrase à rendre."""
    outil: str
    module: str | None
    destination: str | None
    risque: str | None
    niveau: str
    actif: bool
    essentiel: bool
    enfant: str              # « toujours », portée, ou « » : le code de l'outil refuse à un enfant
    distant: bool            # refusé depuis une session distante (critique ou garde-fou « distance »)
    gardes: tuple[str, ...]
    permis: bool
    raison: str = ""


def decision(outil: str, action: str | None = None, contexte: dict | None = None) -> Decision:
    """LA décision du registre pour un appel, quel que soit le canal. `contexte` (tout est facultatif) :
      canal    « voix » (la conversation, défaut), « mission » (travail de fond), « sessions » (une session Claude par
               l'accès MCP : comme une mission, et distante), « cerveau » (agent en ligne de commande : jamais un
               critique), « parametres » (la page) ;
      enfant   un enfant parle (le code de l'outil refuse aussi : on le dit d'avance) ;
      distant  la demande vient d'une session distante (passerelle) ;
      coupes   l'ensemble `coupes()` déjà lu (pour décider de tous les outils d'un coup).
    Rien ici n'accorde ce que le code refuserait : owner_gate, critique, verrou enfant et project_policy jouent toujours."""
    ctx = contexte or {}
    canal = str(ctx.get("canal") or "voix")
    hit = _index().get(outil)
    m, f = (hit if hit else (None, None))
    c = ctx.get("coupes")
    c = coupes() if c is None else c
    est_actif = m is None or m.module in ESSENTIELS or m.module not in c
    gardes = tuple(dict.fromkeys(g.id for g in f.garde_fous)) if f else ()
    niv = niveau(outil, action)
    enfant = _portee_enfant(f)
    distant = bool(f and (f.risque == CRITIQUE or "distance" in gardes))
    d = dict(outil=outil, module=m.module if m else None, destination=m.destination if m else None,
             risque=f.risque if f else None, niveau=niv, actif=est_actif, essentiel=bool(m and m.module in ESSENTIELS),
             enfant=enfant, distant=distant, gardes=gardes)

    def non(raison: str) -> Decision:
        return Decision(**d, permis=False, raison=raison)

    if not est_actif:
        return non(MESSAGE_COUPE.format(nom=m.nom, outil=outil))
    if canal in ("mission", "sessions"):
        from jarvis_core.brain.missions import ACTIONS_SANS_EFFET, SCENE

        if f is None or f.risque == CRITIQUE or outil == "mission" or not (
                (f.risque == LECTURE and outil not in SCENE) or (f.risque == ACTION and outil in ACTIONS_SANS_EFFET)):
            return non(f"outil {outil} hors des missions : lecture hors scène, et quelques actions sans effet extérieur")
    if canal == "cerveau" and (f is None or f.risque == CRITIQUE):
        return non(f"outil {outil} critique : voix et visage du propriétaire, donc Claude sur place")
    if (ctx.get("distant") or canal == "sessions") and distant:
        return non(f"IMPOSSIBLE À DISTANCE : {outil} se fait sur place, par le propriétaire")
    if ctx.get("enfant") and enfant == "toujours":
        return non("c'est un enfant qui parle : cet outil est réservé aux parents")
    if f is not None and f.canaux and canal not in f.canaux:
        return non(f"outil {outil} réservé au canal {', '.join(f.canaux)} : il n'est pas pour « {canal} »")
    return Decision(**d, permis=True)


def refus_coupe(outil: str) -> str | None:
    """Le message à rendre si l'outil appartient à un module coupé (appel resté en vol, commande instantanée)."""
    d = decision(outil)
    return None if d.actif else d.raison


def etat_modules() -> list[dict]:
    """Pour l'API et l'outil `parametres` : chaque destination et ses modules (outils, niveau, essentiel, actif)."""
    c = coupes()
    sortie = []
    for dest, titre in DESTINATIONS.items():
        mods = []
        for m in (m for m in _MODULES if m.destination == dest):
            niv = [niveau(o.nom) for o in m.outils]
            mods.append({
                "module": m.module, "nom": m.nom, "mission": m.mission,
                "niveau": max(niv, key=NIVEAUX.index, default=NIVEAUX[0]),   # un module sans outil : lecture
                "outils": [{"nom": o.nom, "risque": o.risque, "niveau": n} for o, n in zip(m.outils, niv)],
                "essentiel": m.module in ESSENTIELS, "raison": ESSENTIELS.get(m.module, ""),
                "actif": m.module in ESSENTIELS or m.module not in c,
                "reglages": list(reglages_du_module(m.module)),
            })
        sortie.append({"destination": dest, "titre": titre, "modules": mods})
    return sortie


def basculer(module_id: str, actif_: bool, *, source: str = "interface") -> tuple[bool, str]:
    """Coupe ou rallume un module (jarvis.toml). → (fait, phrase). Un essentiel ou un module inconnu est refusé."""
    m = module(module_id)
    if m is None:
        return False, f"module inconnu : {module_id}"
    if not isinstance(actif_, bool):
        return False, "actif attendu (true ou false)"
    if m.module in ESSENTIELS:
        return False, f"le module {m.nom} est essentiel et ne se coupe pas : {ESSENTIELS[m.module]}"
    if actif_ and not reglage_actif(m):
        return False, f"le module {m.nom} dépend du réglage {m.reglage}, coupé : allumez d'abord ce réglage"
    from jarvis_core.socle.config import config

    change = config.ecrire_module(m.module, actif_, source=source)
    etat = "rallumé" if actif_ else "coupé"
    return True, (f"module {m.nom} {etat}" if change else f"module {m.nom} déjà {etat}") + (
        "" if actif_ else f" : {len(m.outils)} outils retirés au prochain tour")


def _fichier_outil(nom: str) -> Path | None:
    from jarvis_core.brain.omarchy_tools import tous

    t = next((t for t in tous() if t.name == nom), None)
    return Path(inspect.getsourcefile(t.handler)) if t is not None else None


def verifier() -> list[str]:
    """Les incohérences entre le registre et le code. Liste vide = tout est bon. Charge TOUS les modules (coupés compris)."""
    from jarvis_core.brain.omarchy_tools import SOCLE, tous
    from jarvis_core.socle.registre import chargeur

    errs: list[str] = list(ERREURS_MANIFESTES)
    code = [t.name for t in tous()]
    errs += chargeur.erreurs()
    vus: dict[str, list[str]] = {}
    for m in _MODULES:
        if m.destination not in DESTINATIONS:
            errs.append(f"{m.module} : destination inconnue « {m.destination} »")
        if not m.mission.strip() or not m.nom.strip():
            errs.append(f"{m.module} : nom ou mission vide")
        for o in m.outils:
            vus.setdefault(o.nom, []).append(m.module)
    if set(ESSENTIELS) - {m.module for m in _MODULES}:
        errs.append(f"essentiels inconnus du registre : {sorted(set(ESSENTIELS) - {m.module for m in _MODULES})}")
    if len({m.module for m in _MODULES}) != len(_MODULES):
        errs.append("identifiant de module en double")
    if {m.destination for m in _MODULES} != set(DESTINATIONS):
        errs.append(f"destinations sans module : {sorted(set(DESTINATIONS) - {m.destination for m in _MODULES})}")
    for nom in code:
        if nom not in vus:
            errs.append(f"{nom} : outil du code rangé dans aucun module")
        elif len(vus[nom]) > 1:
            errs.append(f"{nom} : rangé dans plusieurs modules {vus[nom]}")
    for nom in vus:
        if nom not in code:
            errs.append(f"{nom} : outil inconnu du code (aucun setup(ctx) ne l'enregistre)")
    errs += _verifier_besoins()
    from jarvis_core.socle.registre import connexions

    errs += connexions.verifier()                          # les manifestes des connexions (étape 7)
    sources: dict[Path, str] = {}
    for m in _MODULES:
        for o in m.outils:
            if o.risque not in RISQUES:
                errs.append(f"{o.nom} : risque invalide « {o.risque} »")
            errs += [f"{o.nom} : canal inconnu « {c} »" for c in o.canaux if c not in CANAUX]
            if o.nom in SOCLE and o.risque == CRITIQUE:
                errs.append(f"{o.nom} : outil du socle classé critique")
            for g in o.garde_fous:
                if g.id not in GARDES:
                    errs.append(f"{o.nom} : garde-fou inconnu « {g.id} »")
                path = (_CORE / g.fichier) if g.fichier else _fichier_outil(o.nom)
                if path is None or not path.is_file():
                    errs.append(f"{o.nom} : fichier introuvable pour le garde-fou {g.id}")
                    continue
                src = sources.setdefault(path, path.read_text(encoding="utf-8"))
                if g.appel not in src:
                    errs.append(f"{o.nom} : garde-fou {g.id} introuvable dans {path.name} (« {g.appel} »)")
    return errs


def _verifier_besoins() -> list[str]:
    """Les besoins, sondes et découvertes citent des secrets, réglages, modules et sondes qui existent."""
    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets
    from jarvis_core.socle.registre import modules_sante

    errs: list[str] = []
    ids = {m.module for m in _MODULES}
    for m in _MODULES:
        b = m.besoins
        errs += [f"{m.module} : secret inconnu « {x} »" for x in b.secrets + b.option_secrets if x not in secrets.NOMS]
        errs += [f"{m.module} : réglage inconnu « {x} »" for x in b.reglages + b.option_reglages + b.lus
                 if config.reglage(x) is None]
        errs += [f"{m.module} : module requis inconnu « {x} »" for x in b.modules if x not in ids or x == m.module]
        errs += [f"{m.module} : {e}" for x in m.sondes if (e := modules_sante.valider_sonde(x))]
        errs += [f"{m.module} : {e}" for x in m.decouverte if (e := modules_sante.valider_decouverte(x))]
        if m.reglage and ((r := config.reglage(m.reglage)) is None or r.type != config.BOOL):
            errs.append(f"{m.module} : [module] reglage « {m.reglage} » : un réglage oui/non du schéma est attendu")
    return errs


# ── Le tableau généré ────────────────────────────────────────────────────────────────────────────────────────────────
def _gardes_md(o: Outil) -> str:
    if not o.garde_fous:
        return "aucun"
    return ", ".join(f"`{g.id}`" + (f" ({g.portee})" if g.portee else "") for g in o.garde_fous)


def markdown() -> str:
    from jarvis_core.brain.omarchy_tools import tous

    TOOLS = tous()

    outils = [o for m in _MODULES for o in m.outils]
    n = {r: sum(o.risque == r for o in outils) for r in RISQUES}
    lignes = [
        "# Registre des modules du MCP Jarvis",
        "",
        "Fichier GÉNÉRÉ par `python -m jarvis_core.socle.registre.modules --markdown` (depuis `core/`) à partir des "
        "manifestes `core/jarvis_core/modules/<destination>/<module>/module.toml` (lus par `socle/registre/modules.py`) : ne "
        "pas l'éditer à la main. Le registre décrit, vérifie et décide "
        "(interrupteurs des modules). Les actions critiques sont gardées dans le code des outils par `socle/securite/critique.py`. Cahier des "
        "charges §5.2, §5.3 et §5.5 ; inventaire : `modules-mcp-mark1.md`.",
        "",
        f"**{len(DESTINATIONS)} destinations, {len(_MODULES)} modules, {len(outils)} outils** "
        f"(dans le code : {len(TOOLS)}) : {n[LECTURE]} en lecture, {n[ACTION]} en action, {n[CRITIQUE]} critiques.",
        "",
        "Interrupteurs (3/11) : chaque module se coupe dans la page Paramètres (carte « Modules », section `[modules]` "
        "de jarvis.toml), sauf les **essentiels** : " + ", ".join(f"`{k}`" for k in ESSENTIELS) + ". Un module coupé "
        "disparaît des serveurs MCP au tour suivant, des missions et de l'accès MCP ; `decision()` est la seule "
        "fonction qui rassemble registre et état, sans remplacer aucun garde-fou du code des outils.",
        "",
        "Niveaux (§5.3, d'après ce que fait le code de l'outil, son action la plus forte ; prudent quand c'est ambigu) : "
        "**lecture** = consulte et montre, rien ne change hors de l'interface ; **action** = change quelque chose, avec "
        "les garde-fous existants ; **critique** = production, alimentation d'une machine, accès physique, réseau ou "
        "système en root, identités ; voix **et** visage du propriétaire (`critique`).",
        "",
        "## Vue d'ensemble",
        "",
        "| Destination | Modules | Outils | Lecture | Action | Critique |",
        "|---|---|---|---|---|---|",
    ]
    for d, nom in DESTINATIONS.items():
        mods = [m for m in _MODULES if m.destination == d]
        os_ = [o for m in mods for o in m.outils]
        lignes.append(f"| {nom} | {len(mods)} | {len(os_)} | " + " | ".join(str(sum(o.risque == r for o in os_))
                                                                         for r in RISQUES) + " |")
    lignes += [f"| **Total** | **{len(_MODULES)}** | **{len(outils)}** | **{n[LECTURE]}** | **{n[ACTION]}** | "
               f"**{n[CRITIQUE]}** |", "", "## Garde-fous", "", "| Garde-fou | Ce qu'il garantit |", "|---|---|"]
    lignes += [f"| `{k}` | {v} |" for k, v in GARDES.items()]
    lignes += ["", "## Outils critiques : où en sont les garde-fous", "",
               "La cible §5.3 est la voix **et** le visage du propriétaire, jamais à distance : `socle/securite/critique.py` "
               "(garde-fou `critique`) l'applique depuis le 13/10. « pour : … » = le visage n'est exigé que pour ces "
               "actions de l'outil (les autres sont des lectures ou des actions).", "",
               "| Outil | Module | Garde-fous actuels | Voix | Visage | Pourquoi critique |", "|---|---|---|---|---|---|"]
    for o in critiques():
        voix, visage = voix_et_visage(o.nom)
        portees = [g.portee for g in o.garde_fous if g.id in VISAGE]
        cell = "**non**" if not portees else "oui" if "" in portees else "pour : " + " ; ".join(portees)
        lignes.append(f"| `{o.nom}` | {module_de(o.nom).nom} | {_gardes_md(o)} | {'oui' if voix else '**non**'} | "
                      f"{cell} | {o.note} |")
    for d, nom in DESTINATIONS.items():
        lignes += ["", f"## {nom}", ""]
        for m in (m for m in _MODULES if m.destination == d):
            lignes += [f"### {m.nom} (`{m.module}`)", "", m.mission, ""]
            if m.module in ESSENTIELS:
                lignes += [f"**Essentiel**, ne se coupe pas : {ESSENTIELS[m.module]}.", ""]
            lignes += ["| Outil | Risque | Garde-fous | Socle | Note |", "|---|---|---|---|---|"]
            for o in m.outils:
                lignes.append(f"| `{o.nom}` | {o.risque} | {_gardes_md(o)} | {'oui' if socle(o.nom) else ''} | {o.note} |")
            if m.externes:
                lignes += ["", "Rangé ici, servi par un autre serveur MCP : " + ", ".join(f"`{e}`" for e in m.externes) + "."]
            lignes.append("")
    return "\n".join(lignes).rstrip() + "\n"


def main(argv: list[str]) -> int:
    import logging

    logging.disable(logging.CRITICAL)
    errs = verifier()
    for e in errs:
        print("ERREUR :", e)
    if "--markdown" in argv:
        REGISTRE_MD.write_text(markdown(), encoding="utf-8")
        print(f"écrit : {REGISTRE_MD.relative_to(_REPO)}")
    elif not errs:
        print(f"registre cohérent : {len(_MODULES)} modules, {sum(len(m.outils) for m in _MODULES)} outils")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
