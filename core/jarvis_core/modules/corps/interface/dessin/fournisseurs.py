"""Les fournisseurs (21/12) : un par sujet. Chacun lit des données que Jarvis possède déjà, les filtre selon celui qui
demande AVANT de produire quoi que ce soit, et dit quels modes il sait remplir (le premier est celui par défaut).

Les arbres sont ceux des illustrations du 21/12, repris tels quels (`illustrations.py`, avant ce service).
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .donnees import Attribut, Donnees, Evenement, Lien, Noeud, court

HOME = Path.home()
CORE = Path(__file__).resolve().parents[4]            # core/jarvis_core
DEPOT = CORE.parents[1]                                # la racine du dépôt
PAR_BRANCHE = 14                                       # au-delà, la branche est repliée et le reste résumé


# ── celui qui demande ─────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Demandeur:
    """Le rôle de celui qui demande, calculé par le Core (`agents/roles.py`), jamais donné par l'appelant."""
    role: str

    @classmethod
    def courant(cls) -> "Demandeur":
        from jarvis_core.agents import roles

        return cls(roles.role_courant())

    @property
    def proprietaire(self) -> bool:
        from jarvis_core.agents import roles

        return self.role == roles.PROPRIETAIRE


# ── l'arbre (repris des illustrations) ────────────────────────────────────────────────────────────────────────────
class Arbre:
    """Les nœuds d'un arbre, avec des identifiants sûrs pour Archify et des textes dans le budget."""

    def __init__(self, titre: str, sous_titre: str) -> None:
        self.titre, self.sous_titre = titre, sous_titre
        self.noeuds: list[Noeud] = []
        self._ids: set[str] = set()

    def _id(self, base: str) -> str:
        import hashlib

        s = re.sub(r"[^a-zA-Z0-9_-]+", "_", base).strip("_-")[:40] or "n"
        if not s[0].isalpha():
            s = "n" + s
        if s in self._ids:
            s = f"{s[:30]}_{hashlib.sha1(base.encode()).hexdigest()[:6]}"
        while s in self._ids:
            s += "_"
        self._ids.add(s)
        return s

    def ajouter(self, label: str, parent: str | None = None, sous: str = "", detail: str = "",
                cle: str | None = None, replie: bool = False, fort: bool = False) -> str:
        n = Noeud(id=self._id(cle or f"{parent or ''}.{label}"), label=court(label, 38), parent=parent or None,
                  sous=court(sous, 46) if sous else "", detail=court(detail, 600) if detail else "",
                  replie=replie, fort=fort)
        self.noeuds.append(n)
        return n.id

    def branche(self, parent: str, elements: list[tuple[str, str, str]], quoi: str = "autres") -> None:
        """(label, sous-titre, détail) sous `parent`, dont les PAR_BRANCHE premiers ; le reste en un seul nœud."""
        for label, sous, detail in elements[:PAR_BRANCHE]:
            self.ajouter(label, parent, sous, detail)
        if len(elements) > PAR_BRANCHE:
            reste = elements[PAR_BRANCHE:]
            self.ajouter(f"+ {len(reste)} {quoi}", parent, detail=", ".join(e[0] for e in reste)[:600])

    def donnees(self) -> Donnees:
        return Donnees(self.titre, self.sous_titre, noeuds=self.noeuds)


def _toml(f: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(f.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


class Vide(ValueError):
    """Rien à dessiner dans ce mode (aucune mission, graphe vide…) : le message se dit tel quel."""


# ── jarvis ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _jarvis_arbre() -> Arbre:
    from jarvis_core.socle.registre import modules as registre

    dests, mods, _, _ = registre.charger()
    a = Arbre("Jarvis", "Ses destinations, ses modules et leurs outils")
    racine = a.ajouter("Jarvis", sous="Core · assistant de la maison", fort=True, cle="jarvis")
    for did, nom in dests.items():
        siens = [m for m in mods if m.destination == did]
        if not siens:
            continue
        d = a.ajouter(nom, racine, f"{len(siens)} modules", cle=f"d_{did}")
        for m in siens:
            outils = [o.nom for o in m.outils]
            a.ajouter(m.nom, d, f"{len(outils)} outils" if outils else "", detail=m.mission + (
                "\nOutils : " + ", ".join(outils) if outils else ""), cle=f"m_{did}_{m.module}")
    return a


def jarvis(mode: str, qui: Demandeur) -> Donnees:
    return _jarvis_arbre().donnees()


# ── agents ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _experts() -> dict[str, dict[str, Any]]:
    out = {}
    for f in sorted((CORE / "agents/experts").glob("*/agent.toml")):
        t = _toml(f)
        a, o = t.get("agent") or {}, t.get("outils") or {}
        out[f.parent.name] = {"nom": str(a.get("nom") or f.parent.name), "desc": str(a.get("description") or ""),
                              "outils": [str(x) for x in o.get("noms", [])], "mcp": [str(x) for x in o.get("mcp", [])]}
    return out


def _equipes() -> list[tuple[str, dict[str, Any]]]:
    return [(f.stem, _toml(f).get("equipe") or {}) for f in sorted((CORE / "agents/equipes").glob("*.toml"))]


def _agents_arbre() -> Arbre:
    experts = {k: (v["nom"], v["desc"], ", ".join(v["outils"])) for k, v in _experts().items()}
    a = Arbre("Agents de Jarvis", "Jarvis coordonne ; chaque équipe réunit des experts")
    racine = a.ajouter("Jarvis", sous="Coordinateur", fort=True, cle="jarvis")
    vus: set[str] = set()
    for stem, e in _equipes():
        membres = [str(x) for x in e.get("membres", [])]
        eq = a.ajouter(str(e.get("nom") or stem), racine, f"{len(membres)} experts" if membres else f"{len(e.get('personnages', []))} personnages",
                       str(e.get("description") or ""), cle=f"e_{stem}")
        for x in membres:
            nom, desc, outils = experts.get(x, (x, "", ""))
            a.ajouter(nom, eq, x, desc + (f"\nOutils : {outils}" if outils else ""), cle=f"x_{stem}_{x}")
            vus.add(x)
        for x in e.get("personnages", []):
            f = CORE.parent / "data/personas" / str(x) / "fiche.json"
            d = json.loads(f.read_text("utf-8")) if f.is_file() else {}
            a.ajouter(str((d.get("costume") or {}).get("nom") or x), eq, str(x), str(d.get("mission") or ""), cle=f"p_{stem}_{x}")
    seuls = [x for x in experts if x not in vus]
    if seuls:
        hors = a.ajouter("Hors équipe", racine, f"{len(seuls)} experts", cle="hors")
        a.branche(hors, [(experts[x][0], x, experts[x][1]) for x in seuls], "experts")
    return a


def agents(mode: str, qui: Demandeur) -> Donnees:
    return _agents_arbre().donnees()


# ── automatisations ───────────────────────────────────────────────────────────────────────────────────────────────
def _routines() -> list[dict[str, Any]]:
    try:
        return json.loads((HOME / ".local/share/jarvis/automatisations/automatisations.json").read_text("utf-8"))
    except (OSError, ValueError):
        return []


def _units(*args: str) -> list[str]:
    try:
        out = subprocess.run(["systemctl", "--user", *args, "--no-legend", "--plain", "--no-pager"],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [l.split()[0] for l in out.splitlines() if l.strip()]


def _missions(qui: Demandeur) -> list[Any]:
    """Les missions, de la plus récente à la plus ancienne. Une mission PRIVÉE (confiée à un expert réservé) ne donne
    que son état et ses dates : ni consigne, ni étape, ni résultat ne vont dans une page."""
    from jarvis_core.brain import missions as M

    out = []
    for m in sorted(M.charger_tout().values(), key=lambda m: m.maj, reverse=True):
        if M.privee(m) or not qui.proprietaire:
            m.titre, m.consigne, m.etape, m.resultat, m.erreur = "Mission privée", "", "", "", ""
        out.append(m)
    return out


def _automatisations_arbre() -> Arbre:
    a = Arbre("Automatisations", "Ce qui tourne seul : routines de Jarvis, minuteurs et services")
    racine = a.ajouter("Automatisations", fort=True, cle="auto")
    routines = _routines()
    r = a.ajouter("Routines de Jarvis", racine, f"{len(routines)} routines", cle="routines")
    a.branche(r, [(str(x.get("nom") or x.get("id")),
                   f"{x.get('declencheur', '')}{'' if x.get('actif', True) else ' · coupée'}",
                   str((x.get("action") or {}).get("texte") or "")) for x in routines], "routines")
    minuteurs = _units("list-unit-files", "--type=timer", "--state=enabled")
    t = a.ajouter("Minuteurs", racine, f"{len(minuteurs)} actifs", cle="timers")
    a.branche(t, [(u.removesuffix(".timer"), "", "") for u in minuteurs], "minuteurs")
    services = [u for u in _units("list-units", "--type=service", "--state=running")
                if not u.startswith(("app-", "dbus", "xdg-", "pipewire", "wireplumber", "gvfs", "at-spi", "dconf"))]
    s = a.ajouter("Services en marche", racine, f"{len(services)} services", cle="services")
    a.branche(s, [(u.removesuffix(".service"), "", "") for u in services], "services")
    return a


def _minuteurs() -> list[dict[str, Any]]:
    try:
        out = subprocess.run(["systemctl", "--user", "list-timers", "--all", "--no-legend", "--plain", "--no-pager",
                              "-o", "json"], capture_output=True, text=True, timeout=10).stdout
        return json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def _automatisations_chronologie(qui: Demandeur) -> Donnees:
    d = Donnees("Automatisations dans le temps", "Derniers et prochains passages des minuteurs, routines et missions",
                voies=[("minuteurs", "Minuteurs"), ("routines", "Routines"), ("missions", "Missions")])
    maintenant = time.time()
    for t in _minuteurs():
        nom = str(t.get("unit") or "").removesuffix(".timer")
        if t.get("last"):
            d.evenements.append(Evenement(f"t_{nom}_last", t["last"] / 1e6, f"{nom} · passé", voie="minuteurs", genre="action"))
        if t.get("next") and t["next"] / 1e6 < maintenant + 7 * 86400:
            d.evenements.append(Evenement(f"t_{nom}_next", t["next"] / 1e6, f"{nom} · prochain", voie="minuteurs"))
    for r in _routines():
        nom = str(r.get("nom") or r.get("id"))
        if r.get("cree"):
            d.evenements.append(Evenement(f"r_{r.get('id')}_cree", float(r["cree"]), f"{nom} · créée", voie="routines",
                                          genre="change"))
        if r.get("derniere"):
            d.evenements.append(Evenement(f"r_{r.get('id')}_der", float(r["derniere"]), f"{nom} · lancée",
                                          str(r.get("derniere_issue") or ""), voie="routines", genre="action"))
    for m in _missions(qui):
        if m.fin:
            genre = "alert" if m.etat == "échouée" else "recovery" if m.etat == "terminée" else "default"
            d.evenements.append(Evenement(f"m_{m.id}", m.fin, f"{m.titre} · {m.etat}", m.resultat or m.erreur,
                                          voie="missions", genre=genre))
        elif m.cree:
            d.evenements.append(Evenement(f"m_{m.id}", m.cree, f"{m.titre} · {m.etat}", voie="missions"))
    if not d.evenements:
        raise Vide("aucun passage à dessiner")
    return d


def _automatisations_cycle(qui: Demandeur) -> Donnees:
    """Le cycle d'une mission tel que `brain/missions.py` le code, avec le nombre réel de missions dans chaque état."""
    from jarvis_core.brain import missions as M

    ms = _missions(qui)
    par = {e: [m for m in ms if m.etat == e] for e in M.ETATS}
    pause = [m for m in ms if m.en_pause_limite()]

    def etat(cle: str, label: str, genre: str, liste: list[Any]) -> Noeud:
        return Noeud(cle, label, f"{len(liste)} mission{'s' if len(liste) > 1 else ''}",
                     "\n".join(m.titre for m in liste[:12]), genre=genre)

    d = Donnees("Cycle d'une mission", "Le travail long confié par Jarvis : ses états et combien de missions y sont",
                chemin=[M.EN_ATTENTE, M.EN_COURS, M.TERMINEE])
    d.noeuds = [etat(M.EN_ATTENTE, "En attente", "start", [m for m in par[M.EN_ATTENTE] if m not in pause]),
                etat(M.EN_COURS, "En cours", "active", par[M.EN_COURS]),
                etat(M.TERMINEE, "Terminée", "success", par[M.TERMINEE]),
                etat(M.ECHOUEE, "Échouée", "failure", par[M.ECHOUEE]),
                etat(M.ARRETEE, "Arrêtée", "neutral", par[M.ARRETEE]),
                etat("pause", "En pause", "waiting", pause)]
    d.liens = [Lien(M.EN_ATTENTE, M.EN_COURS, "lancée"), Lien(M.EN_COURS, M.TERMINEE, "résultat"),
               Lien(M.EN_COURS, M.ECHOUEE, "erreur"), Lien(M.EN_COURS, M.ARRETEE, "arrêt"),
               Lien(M.EN_COURS, "pause", "limite d'usage"), Lien("pause", M.EN_COURS, "reprise")]
    return d


def _automatisations_sequence(qui: Demandeur) -> Donnees:
    """La dernière mission, de qui l'a lancée jusqu'aux canaux qui ont rendu son résultat, dans l'ordre réel."""
    ms = _missions(qui)
    if not ms:
        raise Vide("aucune mission à dessiner")
    m = ms[0]
    origine = m.origine.split(":", 1)[0] if m.origine else "conversation"
    if origine == "automatisation":
        routine = next((r for r in _routines() if f"automatisation:{r.get('id')}" == m.origine), {})
        source = str(routine.get("nom") or "une automatisation")
    else:
        source = "la conversation" if origine == "conversation" else origine
    d = Donnees(court(f"Mission · {m.titre}", 40), f"{m.etat} · {m.outils_utilises} outils, {m.tours} tours")
    d.noeuds = [Noeud("origine", origine.capitalize(), source, genre="external"),
                Noeud("jarvis", "Jarvis", "le Core", genre="frontend"),
                Noeud("mission", "Mission", f"expert {m.expert}" if m.expert else "session à part", m.etape, genre="backend")]
    d.liens = [Lien("origine", "jarvis", "lance", time.strftime("%d/%m %H:%M", time.localtime(m.cree))),
               Lien("jarvis", "mission", "confie la consigne")]
    if m.dernier_outil:
        d.liens.append(Lien("mission", "jarvis", f"{m.outils_utilises} outils · dernier : {m.dernier_outil}"))
    fin = {"terminée": "résultat", "échouée": "erreur", "arrêtée": "arrêtée"}.get(m.etat, m.etat)
    d.liens.append(Lien("mission", "jarvis", fin, m.resultat or m.erreur))
    for canal in m.notifie:
        cle = f"c_{canal}"
        d.noeuds.append(Noeud(cle, canal.capitalize(), "rendu", genre="database" if canal == "mémoire" else "frontend"))
        d.liens.append(Lien("jarvis", cle, "rend le résultat"))
    return d


def _automatisations_flux(qui: Demandeur) -> Donnees:
    """Du déclencheur au rendu : ce qui lance chaque routine, les missions qu'elles ont lancées, où le résultat est allé."""
    routines, ms = _routines(), _missions(qui)[:12]
    if not routines and not ms:
        raise Vide("ni routine ni mission à dessiner")
    d = Donnees("Automatisations : du déclencheur au rendu", "Ce qui lance les routines, leurs missions, et où va le résultat",
                etapes=["Déclencheurs", "Routines", "Missions", "Rendu"])
    vus: set[str] = set()

    def ajouter(n: Noeud) -> None:
        if n.id not in vus:
            vus.add(n.id)
            d.noeuds.append(n)

    for r in routines:
        decl = str(r.get("declencheur") or "?")
        genre_d, _, quand = decl.partition(":")
        ajouter(Noeud(f"d_{decl}", quand or genre_d, genre_d, genre="messagebus", etape=0))
        ajouter(Noeud(f"r_{r.get('id')}", str(r.get("nom") or r.get("id")), "coupée" if not r.get("actif", True) else "active",
                      str((r.get("action") or {}).get("texte") or "") if qui.proprietaire else "", genre="backend", etape=1))
        d.liens.append(Lien(f"d_{decl}", f"r_{r.get('id')}", "déclenche"))
    for m in ms:
        if m.origine.startswith(("automatisation:", "routine:")):
            source = f"r_{m.origine.split(':', 1)[1]}"
            if source not in vus:                      # sa routine a été retirée depuis
                source = "r_retiree"
                ajouter(Noeud(source, "Routine retirée", "n'existe plus", genre="backend", etape=1))
        else:
            source = "d_conversation"
            ajouter(Noeud(source, "Conversation", "demandée à Jarvis", genre="frontend", etape=0))
        ajouter(Noeud(f"m_{m.id}", m.titre.removeprefix("Automatisation · "), f"{m.etat}" + (f" · {m.expert}" if m.expert else ""),
                      m.resultat or m.erreur, genre="backend", etape=2))
        d.liens.append(Lien(source, f"m_{m.id}", "lance"))
        for canal in m.notifie:
            ajouter(Noeud(f"c_{canal}", canal.capitalize(), genre="database" if canal == "mémoire" else "frontend", etape=3))
            d.liens.append(Lien(f"m_{m.id}", f"c_{canal}", "rend"))
    return d


def automatisations(mode: str, qui: Demandeur) -> Donnees:
    if mode == "dataflow":
        return _automatisations_flux(qui)
    if mode == "timeline":
        return _automatisations_chronologie(qui)
    if mode == "lifecycle":
        return _automatisations_cycle(qui)
    if mode == "sequence":
        return _automatisations_sequence(qui)
    return _automatisations_arbre().donnees()


# ── mémoire (le graphe des cartes) ────────────────────────────────────────────────────────────────────────────────
NOMS_TYPES = {"email": "Mails", "tache": "Tâches", "appel": "Appels", "doc": "Documents", "contact": "Contacts",
              "projet": "Projets", "evenement": "Événements"}


def _base() -> Path:
    from jarvis_core.modules.memoire.graphe import stockage

    return stockage.BASE


def _lire(sql: str, *args: Any) -> list[sqlite3.Row]:
    c = sqlite3.connect(f"file:{_base()}?mode=ro", uri=True, timeout=5)
    try:
        c.row_factory = sqlite3.Row
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


def _memoire_arbre() -> Arbre:
    from jarvis_core.modules.memoire.graphe import stockage

    a = Arbre("Mémoire de Jarvis", "Les cartes du graphe, par type, les plus récentes d'abord")
    racine = a.ajouter("Mémoire", fort=True, cle="memoire")
    if not _base().is_file():
        a.ajouter("Graphe vide", racine)
        return a
    liens = {r["de"]: r["n"] for r in _lire("SELECT de, COUNT(*) n FROM lien GROUP BY de")}
    for typ in stockage.TYPES:
        rows = _lire("SELECT id, titre, sous_titre, resume, quand FROM noeud WHERE type=? ORDER BY maj DESC", typ)
        if not rows:
            continue
        b = a.ajouter(NOMS_TYPES.get(typ, typ), racine, f"{len(rows)} cartes", cle=f"t_{typ}")
        a.branche(b, [(r["titre"], r["sous_titre"] or r["quand"] or
                       (f"{liens[r['id']]} liens" if liens.get(r["id"]) else ""), r["resume"]) for r in rows], "cartes")
    return a


def _memoire_schema() -> Donnees:
    """Comment le graphe est rangé : ses tables, leurs colonnes et leurs clés, lues dans le fichier lui-même."""
    if not _base().is_file():
        raise Vide("le graphe de la mémoire n'existe pas encore")
    d = Donnees("Mémoire : comment le graphe est rangé", "Les tables de graphe.sqlite3, leurs colonnes et leurs clés")
    tables = [r["name"] for r in _lire("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for t in tables:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", t):
            continue
        cols = _lire(f"PRAGMA table_info({t})")
        fks = {r["from"]: r for r in _lire(f"PRAGMA foreign_key_list({t})")}
        n = _lire(f"SELECT COUNT(*) n FROM {t}")[0]["n"]
        attrs = []
        for c in cols:
            cle = ",".join(k for k, oui in (("pk", c["pk"]), ("fk", c["name"] in fks)) if oui)
            ref = f"{fks[c['name']]['table']}.{fks[c['name']]['to']}" if c["name"] in fks else ""
            attrs.append(Attribut(c["name"], (c["type"] or "").lower(), cle, ref))
        d.noeuds.append(Noeud(t, t, f"{n} lignes", attributs=attrs))
        for col, fk in fks.items():
            d.liens.append(Lien(t, fk["table"], col, plusieurs=True))
    return d


def _memoire_chronologie() -> Donnees:
    from jarvis_core.modules.memoire.graphe import stockage

    if not _base().is_file():
        raise Vide("le graphe de la mémoire n'existe pas encore")
    d = Donnees("Mémoire dans le temps", "Les cartes du graphe, à leur dernière mise à jour",
                voies=[(t, NOMS_TYPES.get(t, t)) for t in stockage.TYPES])
    for r in _lire("SELECT id, type, titre, resume, maj FROM noeud ORDER BY maj DESC LIMIT 60"):
        d.evenements.append(Evenement(r["id"], float(r["maj"]), r["titre"], r["resume"], voie=r["type"]))
    if not d.evenements:
        raise Vide("le graphe de la mémoire est vide")
    return d


def memoire(mode: str, qui: Demandeur) -> Donnees:
    if mode == "erd":
        return _memoire_schema()
    if mode == "timeline":
        return _memoire_chronologie()
    return _memoire_arbre().donnees()


# ── plans ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _documents() -> list[tuple[Path, str, str, float]]:
    """(fichier, titre, état des cases, date) des documents du dépôt, du plus récent au plus ancien."""
    out = []
    for f in sorted(DEPOT.glob("docs/**/*.md"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            texte = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        faits, tous = len(re.findall(r"^\s*- \[[xX]\]", texte, re.M)), len(re.findall(r"^\s*- \[[ xX]\]", texte, re.M))
        titre = next((l.lstrip("# ").strip() for l in texte.splitlines() if l.startswith("#")), f.stem)
        out.append((f, titre, f"{faits}/{tous} cases" if tous else "sans cases", f.stat().st_mtime))
    return out


def _plans_arbre() -> Arbre:
    a = Arbre("Plans", "Plans, passations et feuilles de route du dépôt, avec les cases cochées")
    racine = a.ajouter("Plans de Jarvis", fort=True, cle="plans")
    groupes: dict[str, list[tuple[str, str, str]]] = {}
    for f, titre, etat, _ in _documents():
        rel = f.relative_to(DEPOT / "docs")
        dossier = "/".join(rel.parts[:2]) if len(rel.parts) > 2 else (rel.parts[0] if len(rel.parts) > 1 else "docs")
        groupes.setdefault(dossier, []).append((titre, etat, str(f.relative_to(DEPOT))))
    for dossier, plans in groupes.items():
        g = a.ajouter(dossier, racine, f"{len(plans)} documents", cle=f"g_{dossier}", replie=len(plans) > 6)
        a.branche(g, plans, "documents")
    return a


def _plans_chronologie() -> Donnees:
    docs = _documents()[:60]
    voies = sorted({(f.relative_to(DEPOT / "docs").parts[0] if len(f.relative_to(DEPOT / "docs").parts) > 1 else "docs")
                    for f, *_ in docs})
    d = Donnees("Plans dans le temps", "Les documents du dépôt, à leur dernière modification",
                voies=[(v, v) for v in voies])
    for f, titre, etat, quand in docs:
        rel = f.relative_to(DEPOT / "docs")
        d.evenements.append(Evenement(str(rel), quand, titre, f"{etat} · {f.relative_to(DEPOT)}",
                                      voie=rel.parts[0] if len(rel.parts) > 1 else "docs"))
    if not d.evenements:
        raise Vide("aucun document dans docs/")
    return d


def plans(mode: str, qui: Demandeur) -> Donnees:
    return _plans_chronologie() if mode == "timeline" else _plans_arbre().donnees()


# ── claude ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _claude_arbre() -> Arbre:
    a = Arbre("Structure de Claude", "Le cerveau de Jarvis : compétences, serveurs MCP, extensions et agents")
    racine = a.ajouter("Claude Code", sous="Cerveau de Jarvis", fort=True, cle="claude")
    comp = sorted(p.name for p in (HOME / ".claude/skills").iterdir()
                  if not p.name.startswith(".") and "sauvegarde" not in p.name) if (HOME / ".claude/skills").is_dir() else []
    k = a.ajouter("Compétences", racine, f"{len(comp)} installées", cle="skills")
    a.branche(k, [(n, "", "") for n in comp], "compétences")
    try:
        cfg = json.loads((HOME / ".claude.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    mcp = sorted(cfg.get("mcpServers") or {})          # les noms seulement : jamais une commande ni un jeton
    m = a.ajouter("Serveurs MCP", racine, f"{len(mcp)} serveurs", cle="mcp")
    a.branche(m, [(n, "", "") for n in mcp], "serveurs")
    try:
        reglages = json.loads((HOME / ".claude/settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reglages = {}
    ext = sorted(n for n, actif in (reglages.get("enabledPlugins") or {}).items() if actif)
    if ext:
        e = a.ajouter("Extensions", racine, f"{len(ext)} actives", cle="plugins")
        a.branche(e, [(n.split("@")[0], n.partition("@")[2], "") for n in ext], "extensions")
    agents_ = sorted(p.stem for p in (HOME / ".claude/agents").glob("*.md"))
    if agents_:
        g = a.ajouter("Agents", racine, f"{len(agents_)} agents", cle="agents")
        a.branche(g, [(n, "", "") for n in agents_], "agents")
    return a


def claude(mode: str, qui: Demandeur) -> Donnees:
    return _claude_arbre().donnees()


# ── le registre des fournisseurs ──────────────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Fournisseur:
    quoi: str
    modes: tuple[str, ...]                             # le premier est le mode par défaut
    donnees: Callable[[str, Demandeur], Donnees] | None   # None : le sujet a son propre moteur (l'atlas du code)
    lecteurs: tuple[str, ...] = ("proprietaire",)      # les rôles qui peuvent le lire (agents/roles.py)


FOURNISSEURS: dict[str, Fournisseur] = {
    "jarvis": Fournisseur("la structure de Jarvis : destinations, modules, outils", ("tree",), jarvis),
    "agents": Fournisseur("les équipes et les experts de Jarvis", ("tree",), agents),
    "automatisations": Fournisseur("les routines, minuteurs et services qui tournent seuls",
                                   ("tree", "timeline", "lifecycle", "sequence", "dataflow"), automatisations),
    "memoire": Fournisseur("les cartes du graphe de la mémoire", ("tree", "erd", "timeline"), memoire),
    "plans": Fournisseur("les plans et dessins du dépôt", ("tree", "timeline"), plans),
    "claude": Fournisseur("la structure de Claude : compétences, MCP, extensions, agents", ("tree",), claude),
    "code": Fournisseur("l'atlas des dépendances du code du Core (analyse Archify)", ("atlas",), None),
}
