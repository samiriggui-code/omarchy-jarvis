"""La fiche de lancement d'un projet en dev, « en mode Jarvis » (3/11) : ce qu'il faut savoir et démarrer, et rien de plus.

Une fiche par projet, cherchée dans cet ordre :
  1. `~/.config/jarvis/projets/<projet>.toml` : écrite par le propriétaire (ou par Jarvis à sa demande), hors du dépôt ;
  2. `<projet>/.jarvis/projet.toml` : versionnée avec le projet. Ses commandes ne sont suivies que si le projet est à
     lui (`_claude.trusted_repo`) : le dépôt d'un autre pourrait y glisser n'importe quoi ;
  3. sinon une fiche DÉDUITE, pour un projet à lui qui a une pile compose : `pile_auto.analyser` lit ses fichiers
     compose, ses dépendances, ses profils, ses cibles de dev et ses tests, et en tire la pile légère (3/11, pour TOUS
     les projets). Sans pile compose : l'atelier garde sa détection d'avant (Core FastAPI, front Node).

Le format (exemple complet : `docs/claude/handoff/2026-11-03-atelier-pile-legere/HANDOFF.md`) :

    [projet]
    resume = "GSMS Qualiopi réécrit en Go dans WeKnora."
    [prerequis]
    fichiers = [".env"]                       # sans eux, rien ne démarre et Jarvis dit lequel manque
    [infra]
    compose = "docker-compose.dev.yml"        # la pile LÉGÈRE : les services sans profil
    superposer = []                           # facultatif : d'autres fichiers compose, par-dessus (-f … -f …)
    services = []                             # facultatif : seulement ces services (et ce dont ils dépendent)
    profils = []
    [infra.extras]                            # « avec langfuse » à la voix, ou réglage atelier_pile = complete
    langfuse = ["langfuse"]
    [infra.extras_services]                   # facultatif : un extra désigné par ses services plutôt qu'un profil
    supervision = ["prometheus", "grafana"]
    [[service]]
    role = "api"                              # api | front | autre
    titre = "API (Go)"
    commande = "mise exec go@1.26 -- ./scripts/dev.sh app"
    sante = "http://127.0.0.1:8080/health"    # prêt quand cette adresse répond
    delai_s = 600
    [[test]]
    commande = "go test ./internal/gis/qualiopi/..."

Les commandes partent dans une unité systemd de l'atelier (`mission_launch._unit`), jamais dans le Core.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FICHES = Path(os.environ.get("JARVIS_FICHES_PROJETS", str(Path.home() / ".config/jarvis/projets"))).expanduser()
ROLES = ("api", "front", "autre")
_EXTRA = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")


@dataclass
class Service:
    role: str
    commande: str
    titre: str = ""
    dossier: str = "."
    sante: str = ""
    url: str = ""
    delai_s: int = 300

    def as_dict(self) -> dict[str, Any]:
        return {"role": self.role, "titre": self.titre or self.role, "dossier": self.dossier, "commande": self.commande,
                "sante": self.sante, "url": self.url, "delai_s": self.delai_s}


@dataclass
class Fiche:
    projet: str
    source: str                                  # « fiche » (~/.config), « dépôt » (.jarvis/projet.toml), « déduite »
    resume: str = ""
    fichiers_requis: list[str] = field(default_factory=list)
    compose: str = ""
    profils: list[str] = field(default_factory=list)
    extras: dict[str, list[str]] = field(default_factory=dict)
    services: list[Service] = field(default_factory=list)
    tests: list[tuple[str, str]] = field(default_factory=list)
    chemin: str = ""
    superposer: list[str] = field(default_factory=list)                    # -f supplémentaires
    services_infra: list[str] = field(default_factory=list)                # pile légère nommée service par service
    extras_services: dict[str, list[str]] = field(default_factory=dict)    # extra → services
    profils_services: dict[str, list[str]] = field(default_factory=dict)   # service → ses profils (pour les activer)
    url: str = ""                                                          # le front servi par un conteneur
    analyse: dict[str, Any] = field(default_factory=dict)                  # fiche déduite : ce qui est écarté et pourquoi

    @property
    def vide(self) -> bool:
        return not (self.compose or self.services)

    def manquants(self, folder: Path) -> list[str]:
        """Les fichiers requis absents (un `.env` qui n'est que sur un autre ordinateur, par exemple)."""
        return [f for f in self.fichiers_requis if not (folder / f).exists()]

    @property
    def noms_extras(self) -> list[str]:
        return list(self.extras) + [e for e in self.extras_services if e not in self.extras]

    def services_pour(self, extras: list[str] | None = None, complete: bool = False) -> list[str]:
        """Les services nommés au `up` : la pile légère et les extras demandés ; [] = tous ceux du fichier."""
        if complete or not self.services_infra:
            return []
        out = list(self.services_infra)
        for e in extras or []:
            out += [s for s in self.extras_services.get(e, []) if s not in out]
        return out

    def profils_pour(self, extras: list[str] | None = None, complete: bool = False) -> list[str]:
        """Les profils compose à activer : ceux de la fiche, plus les extras demandés (tous si `complete`), plus ceux
        des services nommés (un service sous profil ne démarre qu'avec son profil)."""
        voulus = list(self.extras) if complete else [e for e in (extras or []) if e in self.extras]
        out = list(self.profils)
        for e in voulus:
            out += [p for p in self.extras[e] if p not in out]
        if complete:
            for ps in self.profils_services.values():
                out += [p for p in ps if p not in out]
            return out
        for s in self.services_pour(extras):           # un seul profil suffit à le réveiller : le plus étroit
            ps = self.profils_services.get(s, [])
            if ps and not any(p in out for p in ps):
                out.append(next((p for p in ps if p != "full"), ps[0]))
        return out

    def commande_infra(self, verbe: str = "up", extras: list[str] | None = None, complete: bool = False) -> list[str]:
        """La commande docker compose de la pile (argv, sans shell). verbe : up | stop | ps."""
        argv = ["docker", "compose", "-f", self.compose]
        for f in self.superposer:
            argv += ["-f", f]
        for p in self.profils_pour(extras, complete):
            argv += ["--profile", p]
        if verbe == "up":
            return argv + ["up", "-d"] + self.services_pour(extras, complete)
        if verbe == "ps":
            return argv + ["ps", "--format", "json"]
        return argv + ["stop"]

    def as_dict(self) -> dict[str, Any]:
        return {"projet": self.projet, "source": self.source, "chemin": self.chemin, "resume": self.resume,
                "fichiers_requis": self.fichiers_requis, "compose": self.compose, "profils": self.profils,
                "extras": self.noms_extras, "services": [s.as_dict() for s in self.services],
                "tests": [{"dossier": d, "commande": c} for d, c in self.tests],
                **({"superposer": self.superposer} if self.superposer else {}),
                **({"pile_legere": self.services_infra, "extras_services": self.extras_services} if self.services_infra else {}),
                **({"url": self.url} if self.url else {}), **({"analyse": self.analyse} if self.analyse else {})}


class FicheInvalide(ValueError):
    pass


def _dossier_sur(folder: Path, sub: str) -> str:
    """Un sous-dossier du projet, jamais au-dehors (« .. », chemin absolu)."""
    sub = (sub or ".").strip() or "."
    if Path(sub).is_absolute() or ".." in Path(sub).parts:
        raise FicheInvalide(f"dossier hors du projet : {sub}")
    if not (folder / sub).is_dir():
        raise FicheInvalide(f"dossier introuvable dans le projet : {sub}")
    return sub


def lire(data: dict[str, Any], folder: Path, source: str, chemin: str = "") -> Fiche:
    """Une fiche validée depuis le TOML déjà lu. FicheInvalide dit ce qui ne va pas."""
    projet = data.get("projet") or {}
    pre = data.get("prerequis") or {}
    infra = data.get("infra") or {}
    f = Fiche(folder.name, source, resume=str(projet.get("resume") or "").strip(), chemin=chemin)
    f.fichiers_requis = [str(x) for x in pre.get("fichiers") or []]
    for x in f.fichiers_requis:
        if Path(x).is_absolute() or ".." in Path(x).parts:
            raise FicheInvalide(f"fichier requis hors du projet : {x}")
    if infra:
        f.compose = str(infra.get("compose") or "").strip()
        if not f.compose or not (folder / f.compose).is_file() or ".." in Path(f.compose).parts:
            raise FicheInvalide(f"fichier compose introuvable dans le projet : {f.compose or '(vide)'}")
        f.superposer = [str(x) for x in infra.get("superposer") or []]
        for x in f.superposer:
            if Path(x).is_absolute() or ".." in Path(x).parts or not (folder / x).is_file():
                raise FicheInvalide(f"fichier compose introuvable dans le projet : {x}")
        f.services_infra = [str(x) for x in infra.get("services") or []]
        for nom, svs in (infra.get("extras_services") or {}).items():
            if not _EXTRA.match(str(nom)):
                raise FicheInvalide(f"nom d'extra invalide : {nom}")
            f.extras_services[str(nom)] = [str(x) for x in (svs if isinstance(svs, list) else [svs])]
        for x in f.services_infra + [x for xs in f.extras_services.values() for x in xs]:
            if not _EXTRA.match(x):
                raise FicheInvalide(f"service compose invalide : {x}")
        f.profils = [str(p) for p in infra.get("profils") or []]
        f.url = str(infra.get("url") or "").strip()
        if f.url and not re.match(r"^https?://[^\s]+$", f.url):
            raise FicheInvalide(f"adresse invalide : {f.url}")
        if f.services_infra:                     # les profils des services nommés, lus dans les fichiers compose
            from .pile_auto import _fusion

            f.profils_services = {n: [str(p) for p in s.get("profiles") or []]
                                  for n, s in _fusion(folder, [f.compose, *f.superposer]).items() if s.get("profiles")}
        for nom, profs in (infra.get("extras") or {}).items():
            if not _EXTRA.match(str(nom)):
                raise FicheInvalide(f"nom d'extra invalide : {nom}")
            f.extras[str(nom)] = [str(p) for p in (profs if isinstance(profs, list) else [profs])]
        for p in f.profils + [p for ps in f.extras.values() for p in ps]:
            if not _EXTRA.match(p):
                raise FicheInvalide(f"profil compose invalide : {p}")
    for s in data.get("service") or []:
        role = str(s.get("role") or "autre")
        if role not in ROLES:
            raise FicheInvalide(f"rôle de service inconnu : {role} ({', '.join(ROLES)})")
        cmd = str(s.get("commande") or "").strip()
        if not cmd:
            raise FicheInvalide(f"service {role} sans commande")
        f.services.append(Service(role, cmd, titre=str(s.get("titre") or ""), dossier=_dossier_sur(folder, s.get("dossier", ".")),
                                  sante=str(s.get("sante") or ""), url=str(s.get("url") or ""),
                                  delai_s=max(10, min(int(s.get("delai_s") or 300), 3600))))
    for t in data.get("test") or []:
        cmd = str(t.get("commande") or "").strip()
        if cmd:
            f.tests.append((_dossier_sur(folder, t.get("dossier", ".")), cmd))
    return f


def deduire(folder: Path) -> Fiche | None:
    """La fiche qu'on peut déduire sans rien inventer (`pile_auto.analyser`), pour un projet qui a une pile compose."""
    from . import pile_auto

    a = pile_auto.analyser(folder)
    if a.vide or not (a.legere or a.natifs):
        return None
    f = Fiche(folder.name, "déduite", compose=a.fichiers[0], superposer=a.fichiers[1:], url=a.url, analyse=a.resume())
    if (folder / ".env.example").is_file() or any((folder / Path(x).parent / ".env.example").is_file() for x in a.fichiers):
        f.fichiers_requis.append(str(Path(a.fichiers[0]).parent / ".env") if Path(a.fichiers[0]).parent != Path(".") else ".env")
    f.services_infra = [n for n in a.legere if _EXTRA.match(n)]
    f.extras_services = {e: [n for n in svs if _EXTRA.match(n)] for e, svs in a.extras.items() if _EXTRA.match(e)}
    f.profils_services = {n: [p for p in ps if _EXTRA.match(p)] for n, ps in a.profils.items()}
    for n in a.natifs:
        f.services.append(Service(n.role, n.commande, titre=n.titre, url=n.url, delai_s=900 if n.role == "api" else 600))
    f.tests = [(".", c) for c in pile_auto.tests_deduits(folder)]
    return f


def en_toml(f: Fiche) -> str:
    """La fiche écrite en TOML, pour que le propriétaire la garde et l'ajuste (~/.config/jarvis/projets/)."""
    q = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731 — une chaîne ou une liste JSON est du TOML valide
    out = [f"# Fiche de lancement de {f.projet}" + (" (déduite par Jarvis : à ajuster librement)" if f.source == "déduite" else ""),
           "[projet]", f"resume = {q(f.resume)}", "", "[prerequis]", f"fichiers = {q(f.fichiers_requis)}", ""]
    if f.compose:
        out += ["[infra]", f"compose = {q(f.compose)}"]
        if f.superposer:
            out.append(f"superposer = {q(f.superposer)}")
        if f.services_infra:
            out.append(f"services = {q(f.services_infra)}            # la pile légère")
        out.append(f"profils = {q(f.profils)}")
        if f.url:
            out.append(f"url = {q(f.url)}")
        if f.extras:
            out += ["", "[infra.extras]"] + [f"{k} = {q(v)}" for k, v in f.extras.items()]
        if f.extras_services:
            out += ["", "[infra.extras_services]                # « lance-le avec … »"] + [f"{k} = {q(v)}" for k, v in f.extras_services.items()]
        out.append("")
    for s in f.services:
        out += ["[[service]]", f"role = {q(s.role)}", f"titre = {q(s.titre)}", f"commande = {q(s.commande)}"]
        if s.dossier not in ("", "."):
            out.append(f"dossier = {q(s.dossier)}")
        if s.sante:
            out.append(f"sante = {q(s.sante)}")
        if s.url:
            out.append(f"url = {q(s.url)}")
        out += [f"delai_s = {s.delai_s}", ""]
    for d, c in f.tests:
        out += ["[[test]]", f"commande = {q(c)}"] + ([f"dossier = {q(d)}"] if d not in ("", ".") else []) + [""]
    return "\n".join(out)


def ecrire(f: Fiche, *, remplacer: bool = False) -> Path:
    """Range la fiche dans ~/.config/jarvis/projets/<projet>.toml ; n'écrase pas une fiche déjà écrite."""
    p = FICHES / f"{f.projet}.toml"
    if p.exists() and not remplacer:
        raise FileExistsError(str(p))
    FICHES.mkdir(parents=True, exist_ok=True)
    p.write_text(en_toml(f), encoding="utf-8")
    return p


def charger(folder: Path, *, confiance: bool | None = None) -> Fiche | None:
    """La fiche du projet (voir l'ordre en tête du module), ou None. FicheInvalide si un fichier est mal écrit.
    `confiance` : le projet est-il à lui ? (par défaut `_claude.trusted_repo`)."""
    if confiance is None:
        from jarvis_core.socle.moteur._claude import trusted_repo

        confiance = trusted_repo(folder)
    perso = FICHES / f"{folder.name}.toml"
    if perso.is_file():
        return lire(_toml(perso), folder, "fiche", str(perso))
    depot = folder / ".jarvis" / "projet.toml"
    if depot.is_file() and confiance:
        return lire(_toml(depot), folder, "dépôt", str(depot))
    return deduire(folder) if confiance else None


def _toml(p: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise FicheInvalide(f"{p} illisible : {exc}") from exc


def connaitre(folder: Path, limite: int = 1800) -> dict[str, Any]:
    """Ce qu'il faut savoir du projet pour en parler : résumé de la fiche, début du HANDOFF / README / CLAUDE.md,
    dernière ligne de git. Rien n'est exécuté."""
    out: dict[str, Any] = {"projet": folder.name}
    for n in ("HANDOFF.md", "README.md", "CLAUDE.md", "GSMS.md"):
        p = folder / n
        if p.is_file():
            try:
                txt = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            out[n] = re.sub(r"\n{3,}", "\n\n", txt)[:limite]
    head = folder / ".git" / "HEAD"
    if head.is_file():
        out["branche"] = head.read_text().strip().rsplit("/", 1)[-1]
    return out


def commande_shell(s: Service) -> str:
    """La commande du service telle que l'unité la lance (bash -lc), précédée de son dossier."""
    return f"cd {shlex.quote(s.dossier)} && {s.commande}" if s.dossier not in ("", ".") else s.commande
