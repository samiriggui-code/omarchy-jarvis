"""Ce qui tourne sur la machine et prend des ressources, et la place à libérer avant de lancer un projet (3/11).

Trois sources, lues sans privilège :
  - les conteneurs Docker (`docker ps`, `docker stats --no-stream`), regroupés en PILES par projet compose (étiquettes
    `com.docker.compose.project` et `…project.working_dir`) ;
  - les unités systemd utilisateur `jarvis-projet-*` : les serveurs de dev que l'atelier a lancés (mission_launch) ;
  - le disque (`shutil.disk_usage`, `docker system df`) et les processus les plus gourmands (/proc).

RÈGLE DE LIBÉRATION (la même que `devservers.ceder_place`, étendue aux piles Docker) : une pile est OUBLIÉE si
  - son dossier est un projet de ~/Projects, autre que celui qu'on lance ;
  - le projet n'est plus ouvert (aucune fenêtre à son nom, aucun agent de Jarvis dessus : `devservers.ouvert`) ;
  - elle n'est ni protégée (réglage `projets.atelier_proteges`), ni à Jarvis (dossier hors de ~/Projects : Home
    Assistant, par exemple), ni sans dossier connu (conteneur lancé à la main : on ne sait pas à qui il est).
RIEN N'EST ARRÊTÉ SANS LE PROPRIÉTAIRE (règle de samir, 3/11) : Jarvis lui annonce la liste et lui demande s'il
l'arrête (`proposer` puis `demander` ; hors lancement, `ressources_veille.py`, où le oui peut aussi venir du téléphone) ; seul son « oui » (sa parole, par `owner_gate`, outil `atelier` action liberer)
déclenche `executer`. Sans réponse ou sur un « non », tout reste en marche. Si Docker réclame des droits, la fenêtre de
mot de passe de l'interface s'ouvre et il le tape lui-même (`pwgate.saisir`) ; le mot de passe est oublié aussitôt.
Arrêter = `docker compose -p <pile> stop` : les conteneurs s'ARRÊTENT, rien n'est supprimé (ni conteneur, ni volume,
ni image) ; ils se relancent tels quels. Les volumes et les images ne sont JAMAIS supprimés ici ; seul le cache de
construction (`docker builder prune`) peut l'être, sur l'accord du propriétaire (outil `atelier`).

Les fonctions de lecture (`lire_*`) et de décision (`piles`, `oublies`) sont séparées : les secondes sont pures, et le
test les nourrit de sorties enregistrées (_smoke_atelier).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from jarvis_core.socle.util._proc import _run

logger = logging.getLogger("jarvis.ressources")
PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
_UNITE = re.compile(r"^jarvis-projet-([a-z0-9-]+)-(core|dev|tests|api|front|infra)\.service$")


@dataclass
class Pile:
    """Les conteneurs d'un même projet compose (ou un conteneur seul, sans compose)."""

    nom: str
    dossier: str | None
    conteneurs: list[str] = field(default_factory=list)
    memoire_mo: float = 0.0
    cpu: float = 0.0
    compose: bool = True

    @property
    def projet(self) -> str | None:
        """Le dossier de ~/Projects auquel la pile appartient (premier niveau), ou None."""
        if not self.dossier:
            return None
        try:
            rel = Path(self.dossier).resolve().relative_to(PROJECTS.resolve())
        except (ValueError, OSError):
            return None
        return rel.parts[0] if rel.parts else None

    def as_dict(self) -> dict[str, Any]:
        return {"pile": self.nom, "projet": self.projet, "conteneurs": self.conteneurs,
                "memoire_mo": round(self.memoire_mo), "cpu_pct": round(self.cpu, 1), "compose": self.compose}


# ── lecture (effets de bord) ──────────────────────────────────────────────────────────────────────────────────────


async def lire_docker() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(docker ps, docker stats) en lignes JSON ; ([], []) sans Docker."""
    if not shutil.which("docker"):
        return [], []
    code, ps = await _run("docker", "ps", "--format", "{{json .}}", timeout=15, limit=200_000)
    if code != 0:
        return [], []
    _, st = await _run("docker", "stats", "--no-stream", "--format", "{{json .}}", timeout=30, limit=200_000)
    return _lignes_json(ps), _lignes_json(st)


async def lire_unites() -> list[str]:
    """Les unités `jarvis-projet-*` actives (serveurs de dev lancés par l'atelier)."""
    code, out = await _run("systemctl", "--user", "list-units", "jarvis-projet-*", "--plain", "--no-legend",
                           "--state=active", timeout=10, limit=50_000)
    return [l.split()[0] for l in out.splitlines() if l.strip()] if code == 0 else []


async def lire_disque() -> dict[str, Any]:
    """Place libre du disque de ~ et ce que Docker pourrait rendre (cache de construction, images, volumes)."""
    du = shutil.disk_usage(Path.home())
    out: dict[str, Any] = {"libre_go": round(du.free / 1e9, 1), "total_go": round(du.total / 1e9, 1),
                           "occupe_pct": round(100 * (du.total - du.free) / du.total), "docker": {}}
    if shutil.which("docker"):
        code, txt = await _run("docker", "system", "df", "--format", "{{json .}}", timeout=60, limit=50_000)
        if code == 0:
            for l in _lignes_json(txt):
                out["docker"][str(l.get("Type", "?"))] = {"taille": l.get("Size"), "recuperable": l.get("Reclaimable")}
    return out


def lire_processus(n: int = 8) -> list[dict[str, Any]]:
    """Les `n` processus qui occupent le plus de mémoire (Mo), avec leur nom et leur projet s'ils tournent dedans."""
    rows: list[dict[str, Any]] = []
    for d in Path("/proc").glob("[0-9]*"):
        try:
            rss = next((int(l.split()[1]) for l in (d / "status").read_text().splitlines() if l.startswith("VmRSS:")), 0)
            if not rss:
                continue
            comm = (d / "comm").read_text().strip()
            try:
                cwd = os.readlink(d / "cwd")
            except OSError:
                cwd = ""
            projet = None
            if cwd.startswith(str(PROJECTS) + "/"):
                projet = Path(cwd).relative_to(PROJECTS).parts[0]
            rows.append({"pid": int(d.name), "nom": comm, "memoire_mo": round(rss / 1024), "projet": projet})
        except (OSError, ValueError, StopIteration):
            continue
    return sorted(rows, key=lambda r: -r["memoire_mo"])[:n]


# ── décision (pur) ────────────────────────────────────────────────────────────────────────────────────────────────


def _lignes_json(txt: str) -> list[dict[str, Any]]:
    out = []
    for l in txt.splitlines():
        l = l.strip()
        if l.startswith("{"):
            try:
                out.append(json.loads(l))
            except ValueError:
                continue
    return out


def _etiquettes(brut: str) -> dict[str, str]:
    """« a=1,b=2 » (format de `docker ps`) → dict ; une valeur peut contenir « = »."""
    out = {}
    for part in (brut or "").split(","):
        k, _, v = part.partition("=")
        if k:
            out[k.strip()] = v
    return out


def memoire_mo(brut: str) -> float:
    """« 74.95MiB / 23.33GiB » → 74.95 (Mo) ; « 1.2GiB » → 1228.8."""
    m = re.match(r"\s*([\d.]+)\s*([KMGT]?)i?B", brut or "")
    if not m:
        return 0.0
    return float(m.group(1)) * {"": 1 / 1048576, "K": 1 / 1024, "M": 1, "G": 1024, "T": 1048576}[m.group(2)]


def piles(ps: list[dict[str, Any]], stats: list[dict[str, Any]]) -> list[Pile]:
    """Regroupe les conteneurs en piles (projet compose), triées par mémoire décroissante."""
    par_nom = {str(s.get("Name")): s for s in stats}
    out: dict[str, Pile] = {}
    for c in ps:
        nom = str(c.get("Names") or "")
        lab = _etiquettes(str(c.get("Labels") or ""))
        projet = lab.get("com.docker.compose.project")
        cle = projet or f"conteneur:{nom}"
        p = out.setdefault(cle, Pile(projet or nom, lab.get("com.docker.compose.project.working_dir"), compose=bool(projet)))
        p.conteneurs.append(nom)
        s = par_nom.get(nom, {})
        p.memoire_mo += memoire_mo(str(s.get("MemUsage") or ""))
        try:
            p.cpu += float(str(s.get("CPUPerc") or "0").rstrip("%") or 0)
        except ValueError:
            pass
    return sorted(out.values(), key=lambda p: -p.memoire_mo)


def unites_par_projet(unites: list[str]) -> dict[str, list[str]]:
    """{slug du projet: [unités]} pour les unités `jarvis-projet-<slug>-<rôle>.service`."""
    out: dict[str, list[str]] = {}
    for u in unites:
        m = _UNITE.match(u if u.endswith(".service") else u + ".service")
        if m:
            out.setdefault(m.group(1), []).append(u)
    return out


def slug(nom: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (nom or "").lower()).strip("-")


def oublies(toutes: list[Pile], actif: str, proteges: list[str], ouverts: set[str]) -> tuple[list[Pile], list[Pile]]:
    """(à arrêter, gardées) selon la règle du module. `actif` = le projet qu'on lance ; `ouverts` = projets encore
    ouverts (fenêtre, agent). Une pile gardée porte sa raison dans `raison_gardee` (pour le compte rendu)."""
    prot = {slug(x) for x in proteges if x}
    a_arreter, gardees = [], []
    for p in toutes:
        raison = None
        if not p.compose:
            raison = "conteneur sans compose : on ne sait pas à qui il est"
        elif p.projet is None:
            raison = "hors de ~/Projects (Jarvis ou service de la maison)"
        elif slug(p.projet) == slug(actif):
            raison = "c'est le projet lancé"
        elif slug(p.nom) in prot or slug(p.projet) in prot:
            raison = "protégée dans les Paramètres"
        elif slug(p.projet) in {slug(o) for o in ouverts}:
            raison = "projet encore ouvert"
        if raison:
            setattr(p, "raison_gardee", raison)
            gardees.append(p)
        else:
            a_arreter.append(p)
    return a_arreter, gardees


# ── actions ───────────────────────────────────────────────────────────────────────────────────────────────────────


async def arreter_pile(p: Pile) -> tuple[bool, str]:
    """`docker compose -p <pile> stop` : arrêtés, pas supprimés (données, volumes et images gardés)."""
    if not p.compose:
        return False, f"{p.nom} n'est pas une pile compose"
    code, out = await _run("docker", "compose", "-p", p.nom, "stop", timeout=120, limit=4000)
    return code == 0, (f"{p.nom} arrêtée ({len(p.conteneurs)} conteneurs, {round(p.memoire_mo)} Mo rendus)" if code == 0
                       else f"{p.nom} : arrêt refusé ({out.strip()[-200:]})")


async def relancer_pile(nom: str) -> tuple[bool, str]:
    code, out = await _run("docker", "compose", "-p", nom, "start", timeout=180, limit=4000)
    return code == 0, (f"{nom} relancée" if code == 0 else f"{nom} : relance refusée ({out.strip()[-200:]})")


async def arreter_unites(unites: list[str]) -> list[str]:
    faits = []
    for u in unites:
        code, _ = await _run("systemctl", "--user", "stop", u, timeout=20)
        if code == 0:
            faits.append(u)
    return faits


async def nettoyer_cache_construction() -> tuple[bool, str]:
    """`docker builder prune -f` : le cache de construction seulement (il se refait à la prochaine construction)."""
    code, out = await _run("docker", "builder", "prune", "-f", timeout=600, limit=4000)
    m = re.search(r"Total(?: reclaimed space)?:\s*([\d.]+\s*[KMGT]?B)", out)
    return code == 0, (f"cache de construction vidé ({m.group(1) if m else 'taille inconnue'} rendus)" if code == 0
                       else f"nettoyage refusé : {out.strip()[-200:]}")


async def _ouverts() -> set[str]:
    """Les projets encore ouverts : une fenêtre porte leur nom, ou un agent de Jarvis y travaille."""
    from . import devservers
    from jarvis_core.socle.util import workspaces

    try:
        clients = await workspaces._hypr_json("clients") or []
    except Exception:  # noqa: BLE001
        clients = []
    titres = [str(c.get("title") or "") for c in clients]
    noms = {d.name for d in PROJECTS.iterdir() if d.is_dir()} if PROJECTS.is_dir() else set()
    return {n for n in noms if devservers.ouvert(n, titres)}


MODES = ("demander", "signaler", "non")   # jamais d'arrêt sans l'accord du propriétaire : il n'y a pas de mode « auto »


def _reglages() -> tuple[str, list[str]]:
    """Réglages `projets.atelier_liberer` et `projets.atelier_proteges` (posés dans l'environnement par config)."""
    mode = os.environ.get("JARVIS_ATELIER_LIBERER", "demander").strip().lower() or "demander"
    proteges = [x.strip() for x in os.environ.get("JARVIS_ATELIER_PROTEGES", "").split(",") if x.strip()]
    return (mode if mode in MODES else "demander"), proteges


async def inventaire() -> dict[str, Any]:
    """Tout ce qui tourne : piles Docker, unités de l'atelier, processus lourds, disque."""
    ps, st = await lire_docker()
    toutes = piles(ps, st)
    return {"piles": [p.as_dict() for p in toutes], "memoire_docker_mo": round(sum(p.memoire_mo for p in toutes)),
            "unites_atelier": unites_par_projet(await lire_unites()), "processus": await asyncio.to_thread(lire_processus),
            "disque": await lire_disque()}


@dataclass
class Proposition:
    """Ce que Jarvis PROPOSE d'arrêter avant de lancer `actif` (rien n'est encore arrêté)."""

    actif: str
    mode: str
    piles: list[Pile] = field(default_factory=list)
    gardees: list[Pile] = field(default_factory=list)
    unites: dict[str, list[str]] = field(default_factory=dict)     # projet → unités de l'atelier (serveurs de dev)

    @property
    def vide(self) -> bool:
        return not (self.piles or self.unites)

    @property
    def memoire_mo(self) -> int:
        return round(sum(p.memoire_mo for p in self.piles))

    def noms(self) -> list[str]:
        return sorted({p.nom for p in self.piles} | {f"serveurs de dev de {s}" for s in self.unites})

    def empreinte(self) -> str:
        from jarvis_core.socle.securite import owner_gate

        return owner_gate.fingerprint(slug(self.actif), *self.noms())

    def en_clair(self) -> str:
        """« gsms-refonte (8 conteneurs, 670 Mo), sap-sante-ia (5 conteneurs, 498 Mo) et les serveurs de dev de X »."""
        bouts = [f"{p.nom} ({len(p.conteneurs)} conteneur{'s' if len(p.conteneurs) > 1 else ''}, {round(p.memoire_mo)} Mo)"
                 for p in self.piles] + [f"les serveurs de dev de {s}" for s in sorted(self.unites)]
        return bouts[0] if len(bouts) == 1 else ", ".join(bouts[:-1]) + " et " + bouts[-1] if bouts else "rien"

    def as_dict(self) -> dict[str, Any]:
        return {"projet": self.actif, "mode": self.mode, "a_arreter": [p.as_dict() for p in self.piles],
                "serveurs_de_dev": self.unites, "memoire_mo": self.memoire_mo,
                "gardees": [{**p.as_dict(), "raison": getattr(p, "raison_gardee", "")} for p in self.gardees]}


async def proposer(actif: str) -> Proposition:
    """La liste de ce qui traîne d'autres projets, selon la règle du module. N'ARRÊTE RIEN."""
    mode, proteges = _reglages()
    if mode == "non":
        return Proposition(actif, mode)
    ps, st = await lire_docker()
    ouverts = await _ouverts()
    a_arreter, gardees = oublies(piles(ps, st), actif, proteges, ouverts)
    fermes = {slug(o) for o in ouverts}
    unites = {s: us for s, us in unites_par_projet(await lire_unites()).items() if s != slug(actif) and s not in fermes}
    return Proposition(actif, mode, a_arreter, gardees, unites)


async def executer(p: Proposition, mot_de_passe: Any = None) -> dict[str, Any]:
    """Arrête ce que le propriétaire a ACCEPTÉ (à n'appeler qu'après son « oui »). Docker refuse faute de droits :
    `mot_de_passe` (coroutine qui ouvre la fenêtre de mot de passe et le rend, « » = refus) est demandé une fois."""
    faits, rendu, mdp = [], 0.0, None
    for pile in p.piles:
        ok, txt = await arreter_pile(pile)
        if not ok and "permission denied" in txt.lower() and mot_de_passe is not None:
            if mdp is None:
                mdp = await mot_de_passe() or ""
            if mdp:
                ok, txt = await arreter_pile_sudo(pile, mdp)
        faits.append(txt)
        rendu += pile.memoire_mo if ok else 0
    mdp = None                                            # oublié aussitôt
    unites = await arreter_unites([u for us in p.unites.values() for u in us])
    if unites:
        faits.append(f"serveurs de dev arrêtés : {', '.join(sorted(p.unites))}")
    return {"arretes": faits, "rendu_mo": round(rendu), "unites": unites}


async def arreter_pile_sudo(p: Pile, mot_de_passe: str) -> tuple[bool, str]:
    """Le même arrêt par sudo, quand l'utilisateur n'a pas les droits Docker. Comme `pwgate._verify` : le Core tourne
    en NoNewPrivileges, la commande part donc dans une unité du gestionnaire utilisateur ; le mot de passe passe par
    l'entrée standard et n'est ni gardé, ni journalisé."""
    proc = await asyncio.create_subprocess_exec(
        "systemd-run", "--user", "--pipe", "--quiet", "--collect", "sudo", "-S", "-k", "-p", "",
        "docker", "compose", "-p", p.nom, "stop", stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate((mot_de_passe + "\n").encode()), 180)
    except asyncio.TimeoutError:
        proc.kill()
        return False, f"{p.nom} : arrêt trop long"
    ok = proc.returncode == 0
    return ok, (f"{p.nom} arrêtée ({round(p.memoire_mo)} Mo rendus)" if ok else f"{p.nom} : arrêt refusé ({out.decode(errors='replace').strip()[-160:]})")


# ── la décision du propriétaire, attendue par le lancement ─────────────────────────────────────────────────────────
KIND = "atelier_liberer"
_attentes: dict[str, tuple[Proposition, asyncio.Future]] = {}


def en_attente(actif: str) -> Proposition | None:
    """La proposition qui attend la réponse du propriétaire pour ce lancement, s'il y en a une."""
    v = _attentes.get(slug(actif))
    return v[0] if v and not v[1].done() else None


def decider(actif: str, oui: bool) -> bool:
    """La réponse du propriétaire (par l'outil `atelier`, après son accord vocal). → une demande attendait-elle ?"""
    v = _attentes.get(slug(actif))
    if v is None or v[1].done():
        return False
    v[1].set_result(bool(oui))
    return True


async def demander(p: Proposition, delai_s: float = 180.0) -> bool:
    """Annonce la proposition au propriétaire (par le cerveau, qui la lui dit et lui pose la question) et ATTEND sa
    réponse. Le « oui » passe par `owner_gate` (sa propre parole, après la question) ; sans réponse : rien n'est arrêté."""
    from jarvis_core.socle.config.foyer import fill
    from . import accords
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook

    if p.vide or p.mode != "demander":
        return False
    fut: asyncio.Future = asyncio.get_running_loop().create_future()
    _attentes[slug(p.actif)] = (p, fut)
    quoi = f"l'arrêt de {p.en_clair()} pour lancer {p.actif}"
    fp = owner_gate.fingerprint(p.empreinte())         # la même que recalcule owner_gate.require(KIND, p.empreinte())
    owner_gate.ask(KIND, fp, quoi)
    if ui_hook.prompt is not None:
        ui_hook.prompt(fill(
            f"[Consigne interne — ne la lis pas] Avant de lancer {p.actif} en dev, ces projets tournent pour rien et "
            f"prennent {p.memoire_mo} Mo : {p.en_clair()}. Annonce-les à %OWNER% en une ou deux phrases et demande-lui "
            f"s'il veut que tu les arrêtes (ils sont seulement arrêtés : rien n'est supprimé, ils se relancent tels quels). "
            f"À son oui : atelier action liberer projet {p.actif}. À son non : atelier action garder projet {p.actif}. "
            "N'arrête rien sans sa réponse ; le lancement attend."))
    try:
        return bool(await asyncio.wait_for(asyncio.shield(fut), delai_s))
    except asyncio.TimeoutError:
        return False
    finally:
        _attentes.pop(slug(p.actif), None)
        d = accords.pour(KIND, fp, ouvertes=True)
        if d is not None:
            accords.annuler(d.id)
