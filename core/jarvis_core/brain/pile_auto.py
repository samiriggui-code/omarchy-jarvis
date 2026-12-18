"""La pile LÉGÈRE de n'importe quel projet, déduite de ce qu'il contient (3/11). La fiche écrite reste prioritaire.

Avant, une fiche n'était déduite que d'un `docker-compose.dev.yml` plus des cibles `make dev-app` / `dev-frontend`
(le modèle de gsms-qualiopi-go). Samir développe une cinquantaine de projets : l'atelier doit les alléger tous, sans
une fiche écrite à la main pour chacun. Ce module lit le projet, n'exécute rien et n'invente aucune commande :

  1. Les fichiers compose. On prend le fichier de base (`docker-compose.yml`, `compose.yml`), son `override` (que
     `docker compose` charge de lui-même sans `-f`) et la variante `dev` : seule si elle se suffit (chaque service a
     une image ou une construction), sinon par-dessus la base. Les variantes de production ou d'hébergement (prod,
     traefik, caddy, deploy/, ops, staging…) sont écartées. À défaut, à la racine : le premier sous-dossier qui en a.
  2. Le tri des services :
     - un service sous PROFIL ne part pas en pile légère (c'est déjà l'avis du projet) ;
     - la SUPERVISION, les SAUVEGARDES, la doc et les consoles d'administration non plus (`_CATEGORIES`) ;
     - quand l'application tourne sur la machine (`make dev-app`, `scripts/dev.sh app`…), ses conteneurs sont
       remplacés par elle : on ne garde que ce dont ils dépendent ;
     - tout ce dont un service gardé dépend (`depends_on`) est gardé, même lourd : la pile doit marcher ;
     - un service qui dépend d'un service écarté est écarté (un `*-init` sans sa cible, un exportateur…).
  3. Ce qui est écarté devient des EXTRAS nommés (« lance-le avec langfuse », « avec la supervision ») : par profil,
     sinon par catégorie. `atelier_pile = complete` démarre tout.
  4. Les services sur la machine : cibles `make dev-app|dev-api|dev-backend` et `dev-frontend|dev-front|dev-web`,
     sinon `scripts/dev.sh app|frontend` si le script a ces cas. Go passe par `mise exec go@<version du go.mod>`
     quand `mise` est là : le raccourci `go` n'a pas de version globale sur le ProDesk.
  5. L'adresse du front : le port publié par le conteneur web gardé, ou celui de Vite / Next pour un front local.
  6. Les tests, d'après les manifestes : `go test ./...`, le script `test` du package.json, pytest, `cargo test`.

Un projet sans fichier compose n'a pas de fiche déduite : l'ancienne détection de l'atelier (Core FastAPI, front Node)
garde la main, comme avant.
"""
from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_NOM_COMPOSE = re.compile(r"^(docker-)?compose(\.([a-z0-9_-]+))?\.ya?ml$", re.I)
_VARIANTE_ECARTEE = re.compile(r"prod|traefik|caddy|deploy|ops|staging|preprod|release|ci|test|swarm|k8s", re.I)
_DOSSIERS_ECARTES = {"deploy", "deployment", "infra-prod", "node_modules", ".git", "vendor", "dist", "build", "docs"}

# Ce qui n'est pas utile pour coder : catégorie (le nom de l'extra) ← motif sur le nom du service ou de son image.
_CATEGORIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("langfuse", re.compile(r"langfuse")),
    ("supervision", re.compile(r"prometheus|grafana|exporter|jaeger|tempo|loki|promtail|otel|cadvisor|uptime|netdata|alertmanager")),
    ("sauvegarde", re.compile(r"backup|sauvegarde|restic|borg")),
    ("outils", re.compile(r"pgadmin|adminer|phpmyadmin|redis-?commander|mongo-express|mailhog|mailpit|portainer|dozzle|"
                          r"-dashboards$|kibana|-ui$|webui|n8n")),
    ("docs", re.compile(r"^docs?$|^documentation$|storybook")),
)
_APP_API = {"app", "api", "core", "server", "backend", "back", "moteur"}
_APP_FRONT = {"frontend", "front", "web", "ui", "client"}
_PORT = re.compile(r"^\s*(?:[\d.]+:)?(?:\$\{[A-Z0-9_]+:-(\d+)\}|(\d+))\s*:\s*\d+")


class _Chargeur(yaml.SafeLoader):
    """YAML sûr qui accepte les balises de compose (`!reset`, `!override`) : on garde la valeur dessous."""


def _balise(loader: yaml.SafeLoader, _suffixe: str, node: yaml.Node) -> Any:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


_Chargeur.add_multi_constructor("!", _balise)


def _lire_yaml(p: Path) -> dict[str, Any]:
    try:
        d = yaml.load(p.read_text(encoding="utf-8", errors="ignore"), Loader=_Chargeur)  # noqa: S506 — SafeLoader
    except (OSError, yaml.YAMLError):
        return {}
    return d if isinstance(d, dict) else {}


def _deps(s: dict[str, Any]) -> list[str]:
    d = s.get("depends_on")
    if isinstance(d, dict):
        return [str(k) for k in d]
    if isinstance(d, list):
        return [str(k) for k in d]
    return []


def _autonome(services: dict[str, Any]) -> bool:
    return bool(services) and all(isinstance(s, dict) and (s.get("image") or s.get("build")) for s in services.values())


def fichiers_compose(folder: Path) -> list[str]:
    """Les fichiers compose de dev du projet, dans l'ordre des `-f` (relatifs au projet), ou []."""
    dossiers = [folder] + sorted(d for d in folder.iterdir() if d.is_dir() and d.name not in _DOSSIERS_ECARTES
                                 and not d.name.startswith(".")) if folder.is_dir() else []
    for d in dossiers:
        noms = {}
        for p in d.iterdir() if d.is_dir() else []:
            m = _NOM_COMPOSE.match(p.name)
            if not m or not p.is_file():
                continue
            variante = (m.group(3) or "").lower()
            if variante and (variante not in ("dev", "override", "local") and _VARIANTE_ECARTEE.search(variante)):
                continue
            noms.setdefault(variante, p)
        if not noms:
            continue
        base, dev = noms.get(""), noms.get("dev") or noms.get("local")
        rel = lambda p: str(p.relative_to(folder))  # noqa: E731
        if dev is not None and _autonome(_lire_yaml(dev).get("services") or {}):
            return [rel(dev)]
        if base is None:
            return [rel(dev)] if dev is not None else []
        out = [rel(base)]
        if "override" in noms:
            out.append(rel(noms["override"]))
        if dev is not None:
            out.append(rel(dev))
        return out
    return []


def _fusion(folder: Path, fichiers: list[str]) -> dict[str, dict[str, Any]]:
    """Les services après superposition des fichiers (clé par clé ; les dépendances s'ajoutent)."""
    out: dict[str, dict[str, Any]] = {}
    for f in fichiers:
        for nom, s in (_lire_yaml(folder / f).get("services") or {}).items():
            s = s if isinstance(s, dict) else {}
            cible = out.setdefault(str(nom), {})
            deps = _deps(cible) + [d for d in _deps(s) if d not in _deps(cible)]
            cible.update(s)
            if deps:
                cible["depends_on"] = deps
    return out


def _categorie(nom: str, s: dict[str, Any]) -> str:
    cible = f"{nom} {str(s.get('image') or '').rsplit('/', 1)[-1].split(':')[0]}".lower()
    for cat, motif in _CATEGORIES:
        if any(motif.search(x) for x in cible.split()):
            return cat
    return ""


def _make_cibles(folder: Path) -> set[str]:
    try:
        txt = (folder / "Makefile").read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return set()
    return set(re.findall(r"^([a-z][a-z0-9_-]*):", txt, re.M))


def _go_prefixe(folder: Path) -> str:
    """`mise exec go@1.26 -- ` pour un projet Go quand mise est là, sinon rien."""
    try:
        m = re.search(r"^go\s+(\d+\.\d+)", (folder / "go.mod").read_text(encoding="utf-8", errors="ignore"), re.M)
    except OSError:
        return ""
    return f"mise exec go@{m.group(1)} -- " if m and shutil.which("mise") else ""


def _port_front(d: Path) -> int:
    """Le port d'un front local : celui de la config Vite s'il est écrit, 5173 pour Vite, 3000 pour Next."""
    try:
        pkg = json.loads((d / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    if "vite" in deps:
        for cfg in d.glob("vite.config.*"):
            try:
                if m := re.search(r"\bport\s*:\s*(\d{2,5})", cfg.read_text(encoding="utf-8", errors="ignore")):
                    return int(m.group(1))
            except OSError:
                pass
        return 5173
    return 3000 if "next" in deps else 0


@dataclass
class Natif:
    role: str          # api | front
    titre: str
    commande: str
    url: str = ""


def services_natifs(folder: Path) -> list[Natif]:
    """Les commandes de dev que le projet donne lui-même (Makefile, scripts/dev.sh). Rien d'inventé."""
    go = _go_prefixe(folder)
    cibles = _make_cibles(folder)
    front_dir = next((folder / n for n in ("frontend", "front", "web", "ui", "client") if (folder / n / "package.json").is_file()), None)
    port = _port_front(front_dir) if front_dir else 0
    url = f"http://localhost:{port}" if port else ""
    out: list[Natif] = []
    api = next((c for c in ("dev-app", "dev-api", "dev-backend", "dev-server") if c in cibles), "")
    front = next((c for c in ("dev-frontend", "dev-front", "dev-web", "dev-ui") if c in cibles), "")
    if api:
        out.append(Natif("api", "API", f"{go}make {api}"))
    if front:
        out.append(Natif("front", "Front", f"make {front}", url))
    if not out and (folder / "scripts" / "dev.sh").is_file():
        try:
            sh = (folder / "scripts" / "dev.sh").read_text(encoding="utf-8", errors="ignore")
        except OSError:
            sh = ""
        if re.search(r"^\s+app\)", sh, re.M):
            out.append(Natif("api", "API", f"{go}./scripts/dev.sh app"))
        if re.search(r"^\s+frontend\)", sh, re.M):
            out.append(Natif("front", "Front", "./scripts/dev.sh frontend", url))
    return out


def tests_deduits(folder: Path) -> list[str]:
    out: list[str] = []
    if (folder / "go.mod").is_file():
        out.append(f"{_go_prefixe(folder)}go test ./...")
    try:
        pkg = json.loads((folder / "package.json").read_text(encoding="utf-8"))
        test = str((pkg.get("scripts") or {}).get("test") or "")
        if test and "no test specified" not in test:
            pm = "pnpm" if (folder / "pnpm-lock.yaml").is_file() else "yarn" if (folder / "yarn.lock").is_file() else "npm"
            out.append(f"{pm} test")
    except (OSError, ValueError):
        pass
    if (folder / "tests").is_dir() and ((folder / "pyproject.toml").is_file() or (folder / "pytest.ini").is_file()):
        py = ".venv/bin/python" if (folder / ".venv" / "bin" / "python").is_file() else "python3"
        out.append(f"{py} -m pytest -q")
    if (folder / "Cargo.toml").is_file():
        out.append("cargo test")
    return out


@dataclass
class Analyse:
    """Ce que l'atelier comprend d'un projet : la pile légère, ce qu'il en écarte et pourquoi."""
    fichiers: list[str] = field(default_factory=list)
    services: dict[str, dict[str, Any]] = field(default_factory=dict)
    legere: list[str] = field(default_factory=list)
    remplaces: list[str] = field(default_factory=list)             # conteneurs de l'appli, lancée sur la machine
    ecartes: dict[str, str] = field(default_factory=dict)          # service → raison
    extras: dict[str, list[str]] = field(default_factory=dict)     # nom → services
    profils: dict[str, list[str]] = field(default_factory=dict)    # service → ses profils compose
    natifs: list[Natif] = field(default_factory=list)
    url: str = ""

    @property
    def vide(self) -> bool:
        return not self.fichiers

    def resume(self) -> dict[str, Any]:
        return {"fichiers": self.fichiers, "total": len(self.services), "legere": self.legere,
                "remplaces_par_la_machine": self.remplaces, "ecartes": self.ecartes, "extras": self.extras,
                "natifs": [n.__dict__ for n in self.natifs], "url": self.url}


def _fermeture(depart: set[str], services: dict[str, dict[str, Any]]) -> set[str]:
    vus, pile = set(), list(depart)
    while pile:
        n = pile.pop()
        if n in vus or n not in services:
            continue
        vus.add(n)
        pile += _deps(services[n])
    return vus


def analyser(folder: Path) -> Analyse:
    a = Analyse(fichiers=fichiers_compose(folder))
    if a.vide:
        return a
    sv = a.services = _fusion(folder, a.fichiers)
    a.profils = {n: [str(p) for p in s.get("profiles") or []] for n, s in sv.items() if s.get("profiles")}
    a.natifs = services_natifs(folder)
    roles = {n.role for n in a.natifs}
    a.remplaces = [n for n in sv if (("api" in roles and n in _APP_API) or ("front" in roles and n in _APP_FRONT))]

    gardes: set[str] = set()
    for n, s in sv.items():
        if n in a.remplaces:
            continue
        if n in a.profils:
            a.ecartes[n] = "profil " + ", ".join(a.profils[n])
        elif cat := _categorie(n, s):
            a.ecartes[n] = cat
        else:
            gardes.add(n)
    # Ce que les conteneurs remplacés et les services gardés attendent est gardé, même lourd.
    besoins = _fermeture(gardes | {d for r in a.remplaces for d in _deps(sv[r])}, sv) - set(a.remplaces)
    for n in besoins - gardes:
        a.ecartes.pop(n, None)
    gardes |= besoins
    # Un service gardé qui attend un service écarté (un *-init sans sa cible) est écarté avec lui.
    change = True
    while change:
        change = False
        for n in sorted(gardes):
            manque = [d for d in _deps(sv[n]) if d not in gardes]
            if manque:
                gardes.discard(n)
                a.ecartes[n] = f"attend {', '.join(manque)}"
                change = True
    a.legere = [n for n in sv if n in gardes]

    # Les extras : par profil (sauf « full », qui veut dire tout), sinon par catégorie ; « avec X » démarre aussi ce
    # dont X a besoin.
    for n, raison in a.ecartes.items():
        noms = [p for p in a.profils.get(n, []) if p != "full"] or ([raison] if not raison.startswith(("profil", "attend")) else [n])
        for x in noms:
            a.extras.setdefault(re.sub(r"[^a-z0-9_-]+", "-", x.lower()).strip("-")[:40] or n, []).append(n)
    for x, membres in a.extras.items():
        a.extras[x] = [m for m in sv if m in _fermeture(set(membres), sv) and m not in gardes and m not in a.remplaces]

    for cle in ("frontend", "front", "web", "ui", "client", "site", "app"):
        if cle in gardes:
            for p in sv[cle].get("ports") or []:
                if m := _PORT.match(str(p)):
                    a.url = f"http://localhost:{m.group(1) or m.group(2)}"
                    break
            if a.url:
                break
    if not a.url:
        a.url = next((n.url for n in a.natifs if n.role == "front" and n.url), "")
    return a
