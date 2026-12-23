"""Ce que chaque grande famille montre quand on y entre (22/12) : de vraies données, lues à la demande, jamais une action.

Chaque lecteur rend la « vue » de sa famille, une forme propre à ce qu'elle contient (la page choisit l'affichage, components/familles) :
  maison           les pièces et leurs appareils ;
  agenda           les sept prochains jours ;                 mails            qui a écrit, sans l'objet ni le texte ;
  memoire          ce qui est gardé, par genre et par date ;  ecole            les notions de la période et les quiz, par enfant ;
  cinema           ce qui est commencé et ce qui arrive ;     camera           le dernier objet montré à la caméra ;
  projets          les dépôts, du plus vivant au plus calme ; atelier          de quoi chaque application est faite ;
  automatisations  déclencheur, action, destination ;         securite         les menaces ouvertes et les machines du réseau ;
  sante            la machine de Jarvis et ses réserves.
Un enfant reconnu n'ouvre ni les mails, ni la mémoire, ni la sécurité. Une lecture ratée lève : c'est `mondes.flux` qui le dit à la page.
"""
from __future__ import annotations

import asyncio
import base64
import datetime as dt
import json
import os
import subprocess
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

Vue = dict[str, Any]
PROJETS = Path.home() / "Projects"
PRIVEES = {"mails", "memoire", "securite"}


class PasPourToi(Exception):
    """La demande vient d'un enfant reconnu."""


async def agenda() -> Vue:
    from jarvis_core.connexions.agenda.client import _events

    if not os.environ.get("JARVIS_GCAL_ICS_URL"):
        return {"jours": [], "vide": "L'agenda n'est pas encore relié."}
    evs = await asyncio.wait_for(asyncio.to_thread(_events, dt.date.today(), 7), 25)
    return {"evenements": [{"quand": e["tri"], "quoi": e["quoi"][:90], "ou": e["ou"][:80], "journee": e["journee"]} for e in evs][:40]}


async def mails() -> Vue:
    from jarvis_core.connexions.mail import client

    if not client._creds():
        return {"lettres": [], "vide": "Les mails ne sont pas encore reliés."}
    rows = await asyncio.wait_for(asyncio.to_thread(client._imap, "inbox", "unread", "", 12), 30)
    return {"lettres": [{"cle": r["uid"], "de": r["de"].strip('" ')[:60], "quand": r["date"]} for r in rows]}


_GENRES = {"contact": "Contacts", "email": "Échanges", "projet": "Projets", "tache": "Tâches", "evenement": "Rendez-vous", "note": "Notes", "document": "Documents"}


def memoire() -> Vue:
    from jarvis_core.modules.memoire.graphe import stockage
    from jarvis_core.modules.memoire.memoire import notes_tools

    branches: dict[str, list[int]] = {}
    for n in stockage.lire(2000)["noeuds"]:
        nom = _GENRES.get(n["type"], n["type"].capitalize())
        branches.setdefault(nom, []).append(int(n["cree"]))
    dossier = Path(getattr(notes_tools, "NOTES_DIR", None) or Path.home() / ".local/share/jarvis/palace-notes")
    if dossier.is_dir() and (notes := [int(f.stat().st_mtime) for f in dossier.rglob("*.md")]):
        branches["Notes"] = branches.get("Notes", []) + notes
    return {"branches": [{"nom": k, "dates": sorted(v)} for k, v in sorted(branches.items(), key=lambda x: -len(x[1]))][:6]}


def ecole() -> Vue:
    """Un plateau par enfant qui a une classe : les notions de la période en cours, et ce que ses quiz ont raté depuis un mois."""
    from jarvis_core.modules.famille.ecole import programme, revisions
    from jarvis_core.modules.famille.personas import personas

    out = []
    for cle, fiche in personas.people().items():
        niveau = programme.niveau_de(fiche.get("classe"))
        if not niveau:
            continue
        v, notes = programme.vue(niveau, dt.date.today()), revisions.bilan(cle)
        if v.get("erreur"):
            continue
        per = v.get("periode") or {}
        out.append({"cle": cle, "nom": str(fiche.get("name") or cle).split()[0].capitalize(), "classe": niveau, "periode": per.get("numero"), "vacances": bool(per.get("en_vacances")),
                    "matieres": [{"nom": m, "notions": [n if len(n) < 120 else n[:117].rsplit(" ", 1)[0] + "…" for n in ns if not n.startswith("…")]} for m, ns in v["notions_de_la_periode"].items()][:6],
                    "justes": sum(x["justes"] for x in notes.values()), "fausses": sum(x["fausses"] for x in notes.values()), "a_revoir": len(revisions.a_revoir(cle))})
    return {"enfants": out, "vide": "Aucun enfant n'a encore de classe dans son profil."}


async def maison() -> Vue:
    """Les pièces et ce qu'elles contiennent. Le plan est un schéma : personne n'a mesuré la maison."""
    from jarvis_core.modules.maison.appareils import inventaire

    pieces: dict[str, list[dict[str, Any]]] = {}
    for a in (await inventaire.inventaire())["appareils"]:
        c = next((x for x in a["composants"] if x["domaine"] == "climate"), None)
        pieces.setdefault(a["piece"] or "Ailleurs", []).append({"id": a["id"], "nom": a["nom"], "type": a["type"], "la": bool((a.get("reseau") or {}).get("en_ligne") or a["en_marche"]), "etat": str(a.get("mesure") or a["etat"])[:60],
                                                               "degres": c.get("actuelle") if c else None, "consigne": c.get("consigne") if c else None, "photo": a.get("photo") or ""})
    return {"pieces": [{"nom": k, "appareils": v} for k, v in sorted(pieces.items(), key=lambda x: -len(x[1]))]}


async def cinema() -> Vue:
    from jarvis_core.modules.maison.cinema import plex

    p = plex.PlexAdapter()
    if not p.configured:
        return {"titres": [], "vide": "Plex n'est pas encore relié."}
    encours, recents = await asyncio.gather(p._fetch("/library/onDeck"), p._fetch("/library/recentlyAdded"))
    titres: list[dict[str, Any]] = []
    for genre, lot in (("commencé", encours), ("ajouté", recents)):
        for m in lot.get("Metadata") or []:
            serie = m.get("grandparentTitle") or m.get("parentTitle") or ""
            nom = str(serie or m.get("title") or "")
            if not nom or any(t["nom"] == nom for t in titres):
                continue
            episode = f"saison {m['parentIndex']}, épisode {m['index']}" if m.get("type") == "episode" and m.get("parentIndex") and m.get("index") else ""
            titres.append({"nom": nom[:80], "detail": episode or str(m.get("year") or ""), "genre": genre, "episode": episode, "affiche": m.get("grandparentThumb") or m.get("parentThumb") or m.get("thumb") or "",
                           "vu": round(100 * m["viewOffset"] / m["duration"]) if m.get("viewOffset") and m.get("duration") else 0})
    titres = titres[:9]

    def affiche(chemin: str) -> str:
        from urllib import parse, request

        q = parse.urlencode({"url": chemin, "width": 300, "height": 450, "minSize": 1, "upscale": 1})
        with request.urlopen(request.Request(f"{p.url}/photo/:/transcode?{q}", headers={"X-Plex-Token": p.token}), timeout=6) as r:
            return f"data:{r.headers.get_content_type()};base64," + base64.b64encode(r.read(400_000)).decode()

    images = await asyncio.gather(*(asyncio.to_thread(affiche, t["affiche"]) for t in titres if t["affiche"]), return_exceptions=True)
    it = iter(images)
    for t in titres:
        x = next(it) if t["affiche"] else ""
        t["affiche"] = x if isinstance(x, str) else ""
    return {"titres": titres, "ecrans": [{"cle": k, "nom": f"Télé {'du' if k == 'salon' else 'de la'} {k}"} for k in sorted(plex.PLAYERS, reverse=True)]}


def camera() -> Vue:
    dossier = Path.home() / ".local/share/jarvis/shots"
    try:
        dits = json.loads((dossier / "captions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dits = {}
    vus = sorted(dossier.glob("obj-*.png"), key=lambda f: f.stat().st_mtime, reverse=True)[:4]
    if not vus:
        return {"objets": [], "vide": "Montrez un objet à la caméra : je le garde ici, avec ce que j'y ai lu."}
    import cv2

    out = []
    for f in vus:
        img = cv2.imread(str(f))
        if img is None:
            continue
        h, w = img.shape[:2]
        e = min(1.0, 900 / max(h, w))
        ok, jpg = cv2.imencode(".jpg", cv2.resize(img, (int(w * e), int(h * e)), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 82])
        if ok:
            out.append({"cle": f.stem, "image": "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode(), "quand": int(f.stat().st_mtime), "dit": str(dits.get(f.stem) or "")[:200], "large": w, "haut": h})
    return {"objets": out}


def _git(d: Path, *a: str) -> str:
    try:
        return subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True, timeout=6, check=False).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _depot(d: Path) -> dict[str, Any] | None:
    from jarvis_core.modules.dev.projets.projets_tools import _masque

    t, _, reste = _git(d, "log", "-1", "--format=%ct%x09%s").partition("\t")
    if not t.isdigit():
        return None
    return {"nom": d.name, "quand": int(t), "dernier": _masque(reste, 110), "branche": _git(d, "rev-parse", "--abbrev-ref", "HEAD")[:60], "rythme": int(_git(d, "rev-list", "--count", "--since=30.days", "HEAD") or 0)}


def projets() -> Vue:
    dossiers = [d for d in PROJETS.iterdir() if (d / ".git").is_dir()]
    with ThreadPoolExecutor(6) as ex:
        depots = sorted((x for x in ex.map(_depot, dossiers) if x), key=lambda x: -x["quand"])
        tete = depots[:12]
        for x, n in zip(tete, ex.map(lambda x: len(_git(PROJETS / x["nom"], "status", "--porcelain", "-uno").splitlines()), tete), strict=True):
            x["modifies"] = n
    return {"depots": tete, "total": len(depots)}


def atelier() -> Vue:
    from jarvis_core.modules.dev.projets import atelier_tools

    out = []
    for x in atelier_tools.recensement():
        c, pieces = x.get("conteneurs") or {}, [str(s) for s in x.get("sur_la_machine") or []]
        if pieces or c.get("legere"):
            out.append({"nom": x["projet"], "pieces": pieces[:6], "conteneurs": c.get("legere", 0), "total": c.get("total", 0), "extras": [str(e) for e in x.get("extras") or []][:4], "manque": [str(m)[:60] for m in (x.get("manque") or [])][:3]})
    return {"applis": sorted(out, key=lambda x: -(len(x["pieces"]) + x["conteneurs"]))[:14]}


async def automatisations() -> Vue:
    from jarvis_core.automatisation import declencheurs, sources

    out = []
    for a in await sources.toutes():
        p = sources.prochaine(a)
        try:
            quand = declencheurs.decrire(a.declencheur) if a.declencheur else ""
        except declencheurs.DeclencheurInvalide:
            quand = ""
        out.append({"cle": a.id, "nom": a.libelle()[:80], "quand": quand[:80], "action": a.action.resume()[:110], "ou": a.destination, "actif": a.actif, "prochaine": int(p.timestamp()) if p else 0, "derniere": int(a.derniere), "issue": a.derniere_issue[:40], "source": a.source})
    return {"circuits": sorted(out, key=lambda x: (not x["actif"], x["prochaine"] or 9e12))[:12]}


def securite() -> Vue:
    from jarvis_core.modules.maison.reseau import decouverte
    from jarvis_core.modules.monde.veille import stockage

    e = stockage.etat()
    menaces = [{"cle": m["id"], "titre": m["titre"][:90], "cible": m["cible"][:60], "etat": m["etat"], "confiance": m["confiance"]} for m in e["menaces"] if m["etat"] in ("analyse", "confirmee")]
    machines = [{"nom": h["nom"][:40], "debit": int(h.get("debit_rx") or 0) + int(h.get("debit_tx") or 0), "connue": "inconnu" not in h["nom"].lower()} for h in decouverte.machines()]
    return {"menaces": menaces[:6], "machines": sorted(machines, key=lambda m: -m["debit"])[:14], "compteurs": e["compteurs"]}


def _reserves() -> list[dict[str, Any]]:
    """Ce qui reste, en %, des limites des agents, lues par la barre d'Omarchy. Rien d'autre que ce qu'elle a vraiment lu."""
    from jarvis_core.modules.bureau.mains.desktop_plus_tools import _STATE

    out = []
    for f in sorted((_STATE / "agents/usage").glob("*.json")):
        try:
            u = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if u.get("ready"):
            out += [{"nom": f"{u.get('name')}, {str(x['label']).lower()}", "reste": max(0, 100 - round(x["percent"] * 100))} for x in u.get("limits", []) if x.get("percent") is not None]
    return out[:3]


def sante() -> Vue:
    import shutil

    def lu(p: str) -> str:
        try:
            return Path(p).read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    cpu = next((x.split(":", 1)[1].strip() for x in lu("/proc/cpuinfo").splitlines() if x.startswith("model name")), "")
    mem = {x.split(":")[0]: int(x.split()[1]) for x in lu("/proc/meminfo").splitlines() if len(x.split()) > 1}
    d = shutil.disk_usage("/")
    tours = [int(v) for f in Path("/sys/class/hwmon").glob("*/fan*_input") if (v := lu(str(f))).isdigit()]
    return {"modele": lu("/sys/class/dmi/id/product_name"), "cpu": cpu.replace("(R)", "").replace("(TM)", "").split(" @")[0].replace("Intel ", "").replace(" CPU", ""), "coeurs": os.cpu_count(),
            "ram_libre": round(mem.get("MemAvailable", 0) / 1048576), "ram": round(mem.get("MemTotal", 0) / 1048576), "disque_libre": d.free // 1024**3, "disque": d.total // 1024**3,
            "ventilateur": max(tours) if tours else None, "allume_depuis": int(time.time() - float((lu("/proc/uptime") or "0").split()[0])), "reserves": _reserves()}


LECTEURS: dict[str, Callable[[], Vue | Awaitable[Vue]]] = {f.__name__: f for f in (maison, agenda, mails, memoire, ecole, cinema, camera, projets, atelier, automatisations, securite, sante)}


async def lire(famille: str) -> Vue:
    if famille in PRIVEES:
        from jarvis_core.socle.util._proc import _child

        if await asyncio.to_thread(_child):
            raise PasPourToi
    f = LECTEURS[famille]
    return await f() if asyncio.iscoroutinefunction(f) else await asyncio.to_thread(f)   # type: ignore[arg-type]


__all__ = ["LECTEURS", "PRIVEES", "PasPourToi", "lire"]
