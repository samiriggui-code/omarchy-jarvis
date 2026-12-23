"""Les actualités du brief (19/10) : la France, l'Europe et le monde, une vidéo du jour, la tech et l'IA, les nouveaux
projets et les dépôts qui comptent pour le propriétaire, et ses notifications Facebook et LinkedIn.

Fluide et concis : trois titres par rubrique au plus, récupérés EN PARALLÈLE (délai court par source) et gardés 15 min
en cache (le brief du soir ne refait pas le travail du matin à la minute près). Une source muette est sautée et dite.

Sources (lecture seule, publiques) :
  - presse : flux RSS de franceinfo, Le Monde, France 24, RFI (avec leurs images) ; vidéos : chaînes YouTube de
    France 24 et franceinfo (flux publics, sans clé) ;
  - tech et IA : 01net (IA), The Verge (IA), la une de Hacker News (API Algolia) ;
  - dépôts : recherche GitHub par `gh api` (le compte du propriétaire, quota authentifié) — les nouveaux dépôts les plus
    suivis de la semaine, et ceux de ses sujets (JARVIS_ACTUS_SUJETS, sujets GitHub séparés par des virgules) ;
  - réseaux : notifications Facebook et LinkedIn lues dans le navigateur de Jarvis (profil gardé, ~/.local/share/
    jarvis/browser, où il s'est connecté lui-même) ; jamais de mot de passe, rien n'est cliqué ni publié. Pas connecté :
    on le dit. JARVIS_ACTUS_RESEAUX=0 coupe la lecture.

Fenêtres (`display`) : partie « monde » (France, Europe, Monde, la vidéo du jour, les réseaux) et partie « tech » (Tech et
IA, Hacker News, nouveaux projets, dépôts pour lui) ; le brief enchaîne les deux.
"""
from __future__ import annotations

import asyncio
import html
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text

CACHE = Path.home() / ".cache/jarvis/actus.json"
CACHE_S = 15 * 60
DELAI_S = 6.0
PAR_RUBRIQUE = 3

PRESSE: dict[str, list[tuple[str, str]]] = {
    "france": [("franceinfo", "https://www.francetvinfo.fr/titres.rss"), ("Le Monde", "https://www.lemonde.fr/rss/une.xml")],
    # rubriques ciblées : les flux généraux mêlaient le sport ou les États-Unis à « Europe » et « Monde »
    "europe": [("Le Monde", "https://www.lemonde.fr/europe/rss_full.xml"), ("France 24", "https://www.france24.com/fr/europe/rss")],
    "monde": [("Le Monde", "https://www.lemonde.fr/international/rss_full.xml"), ("RFI", "https://www.rfi.fr/fr/monde/rss")],
    "tech": [("01net · IA", "https://www.01net.com/actualites/intelligence-artificielle/feed/"),
             ("The Verge · IA", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml")],
}
VIDEOS = [("France 24", "https://www.youtube.com/feeds/videos.xml?channel_id=UCCCPCZNChQdGa9EkATeye4g"),
          ("franceinfo", "https://www.youtube.com/feeds/videos.xml?channel_id=UCO6K_kkdP-lnSCiO3tPx7WA")]
HN = "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=12"
SUJETS_DEFAUT = "mcp,ai-agents,claude,llm,hyprland,home-assistant,nextjs,threejs"
RESEAUX = {"LinkedIn": "https://www.linkedin.com/notifications/", "Facebook": "https://www.facebook.com/notifications"}
FENETRE_OUVERTE = "la fenêtre de connexion du navigateur de Jarvis est encore ouverte : fermez-la, puis redemandez-moi"
# Le propriétaire se connecte dans un Chromium normal, dont les cookies sont chiffrés avec le trousseau du système.
# Playwright impose d'office un autre coffre (« basic ») : la session serait illisible, donc « pas connecté ».
COFFRE_PLAYWRIGHT = "--password-store=basic"
COFFRE_SYSTEME = "--password-store=gnome-libsecret"


# ── presse et vidéos ─────────────────────────────────────────────────────────────────────────────────────────────────
def _propre(t: str, n: int) -> str:
    t = re.sub(r"<[^>]+>", " ", html.unescape(t or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _quand(e: Any) -> datetime | None:
    st = e.get("published_parsed") or e.get("updated_parsed")
    return datetime.fromtimestamp(time.mktime(st), tz=timezone.utc) if st else None


def _image(e: Any) -> str:
    for cle in ("media_content", "media_thumbnail"):
        for m in e.get(cle) or []:
            if m.get("url") and not str(m.get("type", "")).startswith(("video", "audio")):
                return m["url"]
    for l in e.get("links") or []:
        if str(l.get("type", "")).startswith("image") and l.get("href"):
            return l["href"]
    m = re.search(r'<img[^>]+src="([^"]+)"', e.get("summary", "") or "")
    return m.group(1) if m else ""


def _flux(url: str) -> list[Any]:
    import feedparser
    import requests

    r = requests.get(url, timeout=DELAI_S, headers={"User-Agent": "Mozilla/5.0 (Jarvis, brief personnel)"})
    r.raise_for_status()
    return list(feedparser.parse(r.content).entries)


def _heure(d: datetime | None) -> str:
    if not d:
        return ""
    loc = d.astimezone()
    return loc.strftime("%H:%M") if loc.date() == datetime.now().date() else loc.strftime("hier %H:%M") \
        if loc.date() == (datetime.now() - timedelta(days=1)).date() else loc.strftime("%d/%m")


def _cle(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", t.lower())[:60]


_VIDES = set("le la les un une des de du d l et en au aux a à dans sur pour par avec qui que ne pas son sa ses ce cette est "
             "the of to in and for on with".split())


def _mots(t: str) -> set[str]:
    from jarvis_core.socle.util.texte import plier_ascii

    t = plier_ascii(t)
    return {m for m in re.findall(r"[a-z0-9]{3,}", t) if m not in _VIDES}


def _meme_sujet(a: str, b: str) -> bool:
    """Deux titres sur la même info (même sujet dit autrement par deux journaux) : au moins 40 % de mots en commun."""
    x, y = _mots(a), _mots(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.4


def _presse(rubrique: str, entrees: dict[str, list[Any]], depuis: datetime, vus: list[str]) -> list[dict[str, Any]]:
    """Les titres récents d'une rubrique, en alternant les sources, sans la même info deux fois (ni d'une rubrique à
    l.autre). La tech publie moins souvent : 72 h."""
    if rubrique == "tech":
        depuis = min(depuis, datetime.now(timezone.utc) - timedelta(hours=72))
    par_source: list[list[dict[str, Any]]] = []
    for source, _url in PRESSE[rubrique]:
        items = []
        for e in entrees.get(source + rubrique) or []:
            d = _quand(e)
            if d and d < depuis:
                continue
            titre = re.sub(r"^(EN DIRECT|DIRECT|VIDÉO|VIDEO)\s*[,:–-]\s*", "", _propre(e.get("title", ""), 140), flags=re.I)
            if not titre:
                continue
            items.append({"titre": titre, "source": source, "heure": _heure(d), "image": _image(e),
                          "lien": e.get("link", ""), "resume": _propre(e.get("summary", ""), 170), "_d": d})
        par_source.append(items)
    choisis: list[dict[str, Any]] = []
    for i in range(PAR_RUBRIQUE * 2):
        for items in par_source:
            if i < len(items) and len(choisis) < PAR_RUBRIQUE and not any(_meme_sujet(items[i]["titre"], v) for v in vus):
                choisis.append(items[i])
                vus.append(items[i]["titre"])
    for c in choisis:
        c.pop("_d", None)
    return choisis


def _videos(entrees: dict[str, list[Any]], depuis: datetime) -> list[dict[str, Any]]:
    out = []
    for source, _url in VIDEOS:
        for e in (entrees.get(source + "video") or [])[:3]:
            d, vid = _quand(e), e.get("yt_videoid") or ""
            if vid and (not d or d >= depuis):
                out.append({"titre": _propre(e.get("title", ""), 120), "source": source, "heure": _heure(d), "video": vid,
                            "image": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", "lien": f"https://www.youtube.com/watch?v={vid}",
                            "_d": d})
    out.sort(key=lambda x: x["_d"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    for x in out:
        x.pop("_d", None)
    return out[:2]


# ── tech, Hacker News, GitHub ────────────────────────────────────────────────────────────────────────────────────────
def _hn() -> list[dict[str, Any]]:
    import requests

    hits = requests.get(HN, timeout=DELAI_S).json().get("hits") or []
    hits.sort(key=lambda h: h.get("points") or 0, reverse=True)
    return [{"titre": _propre(h.get("title", ""), 120), "source": f"Hacker News · {h.get('points', 0)} points",
             "lien": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"} for h in hits[:PAR_RUBRIQUE]]


# l'interface peut être vue par les enfants : pas de dépôt pour adultes dans le brief
_ADULTE = re.compile(r"nsfw|porn|hentai|onlyfans|\bsex|xxx|nude|adult|r18|18\+", re.I)


def _gh(q: str, n: int) -> list[dict[str, Any]]:
    r = subprocess.run(["gh", "api", "-X", "GET", "search/repositories", "-f", f"q={q}", "-f", "sort=stars", "-f", f"per_page={n + 4}"],
                       capture_output=True, text=True, timeout=DELAI_S + 4)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:120] or "gh api a échoué")
    return [{"titre": d["full_name"], "source": f"★ {d['stargazers_count']}" + (f" · {d['language']}" if d.get("language") else ""),
             "resume": _propre(d.get("description") or "", 140), "lien": d["html_url"]}
            for d in json.loads(r.stdout).get("items", [])
            if not _ADULTE.search(" ".join([d["full_name"], d.get("description") or "", *(d.get("topics") or [])]))][:n]


def _depots() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Les nouveaux dépôts les plus suivis de la semaine, puis ceux des sujets du propriétaire (15 derniers jours)."""
    semaine = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d")
    neufs = _gh(f"created:>{semaine} stars:>200", PAR_RUBRIQUE)
    deja = {d["titre"] for d in neufs}
    quinze = (datetime.now() - timedelta(days=15)).strftime("%Y-%m-%d")
    sujets = [s.strip() for s in (os.environ.get("JARVIS_ACTUS_SUJETS") or SUJETS_DEFAUT).split(",") if s.strip()][:6]
    pour_lui: list[dict[str, Any]] = []
    with ThreadPoolExecutor(4) as ex:
        for sujet, res in zip(sujets, ex.map(lambda s: _gh(f"topic:{s} created:>{quinze} stars:>20", 2), sujets)):
            for d in res:
                if d["titre"] not in deja:
                    deja.add(d["titre"])
                    pour_lui.append({**d, "source": f"{d['source']} · {sujet}"})
    pour_lui.sort(key=lambda d: int(re.sub(r"\D", "", d["source"].split("·")[0]) or 0), reverse=True)
    return neufs, pour_lui[:PAR_RUBRIQUE]


# ── réseaux : notifications Facebook et LinkedIn, dans le navigateur de Jarvis ───────────────────────────────────────
_LIRE_NOTIFS = r"""
() => {
  const vus = new Set(), out = [];
  // repères de décembre 2026 (LinkedIn : carte ; Facebook : lien d'une notification), puis les anciens en secours
  let zones = document.querySelectorAll('[data-view-name="notification-card"], a[href*="notif_id="]');
  if (!zones.length) zones = document.querySelectorAll(
    '[role="main"] [role="article"], [role="main"] article, main article, [role="main"] li, main li');
  for (const z of zones) {
    const t = (z.innerText || '').replace(/\s+/g, ' ').trim();
    if (t.length < 25 || t.length > 400 || vus.has(t)) continue;
    vus.add(t); out.push(t);
    if (out.length >= 6) break;
  }
  const mdp = !!document.querySelector('input[type="password"]');
  return { url: location.href, mdp, notifs: out };
}
"""


async def _reseaux() -> dict[str, Any]:
    """Les dernières notifications, ou pourquoi on ne les a pas (pas connecté, navigateur occupé, coupé)."""
    if os.environ.get("JARVIS_ACTUS_RESEAUX", "1") == "0":
        return {}
    from jarvis_core.modules.bureau.mains.browser_tools import PROFILE, _state

    out: dict[str, Any] = {}
    ctx, a_fermer, pw = _state.get("ctx"), False, None
    if ctx is None:
        # Un Chromium ouvert à la main sur ce profil le verrouille : on ne le dérange pas.
        if subprocess.run(["pgrep", "-f", f"user-data-dir={PROFILE}"], capture_output=True).returncode == 0:
            return {n: {"statut": FENETRE_OUVERTE} for n in RESEAUX}
        try:
            from playwright.async_api import async_playwright

            pw = await async_playwright().start()
            ctx = await pw.chromium.launch_persistent_context(str(PROFILE), executable_path="/usr/bin/chromium", headless=True,
                                                              locale="fr-FR", chromium_sandbox=True,
                                                              ignore_default_args=[COFFRE_PLAYWRIGHT], args=[COFFRE_SYSTEME])
            a_fermer = True
        except Exception as exc:  # noqa: BLE001
            if pw:
                await pw.stop()
            if isinstance(exc, ModuleNotFoundError):
                statut = f"lecture impossible : le module Python « {exc.name} » manque (core/requirements.txt)"
            elif re.search(r"ProcessSingleton|SingletonLock|profile is already in use", str(exc), re.I):
                statut = FENETRE_OUVERTE
            else:
                statut = f"navigateur indisponible ({type(exc).__name__})"
            return {n: {"statut": statut} for n in RESEAUX}
    try:
        for nom, url in RESEAUX.items():
            page = await ctx.new_page()
            try:
                await page.goto(url, timeout=15000, wait_until="domcontentloaded")
                await page.wait_for_timeout(3500)
                r = await page.evaluate(_LIRE_NOTIFS)
                if r.get("mdp") or re.search(r"login|checkpoint|signin|authwall", r.get("url", ""), re.I):
                    out[nom] = {"statut": "pas connecté dans le navigateur de Jarvis (à faire une fois : outil social, connexion)"}
                else:
                    out[nom] = {"notifs": [_propre(t, 150) for t in r.get("notifs") or []][:PAR_RUBRIQUE]}
                    if not out[nom]["notifs"]:
                        out[nom]["statut"] = "aucune notification lisible"
            except Exception as exc:  # noqa: BLE001
                out[nom] = {"statut": f"page non lue ({type(exc).__name__})"}
            finally:
                await page.close()
    finally:
        if a_fermer:
            await ctx.close()
            await pw.stop()
    return out


# ── collecte ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _collecter_web(depuis: datetime) -> dict[str, Any]:
    taches: dict[str, Any] = {}
    noms: dict[str, str] = {"hn": "Hacker News", "depots": "GitHub"}
    with ThreadPoolExecutor(10) as ex:
        for rub, sources in PRESSE.items():
            for source, url in sources:
                taches[source + rub], noms[source + rub] = ex.submit(_flux, url), source
        for source, url in VIDEOS:
            taches[source + "video"], noms[source + "video"] = ex.submit(_flux, url), f"{source} (vidéos)"
        taches["hn"] = ex.submit(_hn)
        taches["depots"] = ex.submit(_depots)
        res, muettes = {}, []
        for k, f in taches.items():
            try:
                res[k] = f.result(timeout=DELAI_S + 12)
            except Exception:  # noqa: BLE001
                res[k] = None
                muettes.append(noms[k])
    vus: list[str] = []
    out: dict[str, Any] = {rub: _presse(rub, res, depuis, vus) for rub in ("france", "europe", "monde", "tech")}
    out["videos"] = _videos(res, depuis)
    out["hn"] = res.get("hn") or []
    out["neufs"], out["pour_lui"] = res.get("depots") or ([], [])
    out["muettes"] = sorted(set(muettes))
    return out


async def collecter(moment: str, frais: bool = False) -> dict[str, Any]:
    if not frais:
        try:
            c = json.loads(CACHE.read_text())
            if time.time() - c.get("t", 0) < CACHE_S and c.get("moment") == moment:
                if any(r.get("statut") == FENETRE_OUVERTE for r in (c.get("reseaux") or {}).values()):
                    c["reseaux"] = await _reseaux()  # fenêtre fermée depuis : on ne ressert pas l'ancien refus
                    CACHE.write_text(json.dumps(c, ensure_ascii=False))
                return c
        except (OSError, ValueError):
            pass
    # le matin : depuis la veille au soir ; le soir : depuis le matin
    depuis = datetime.now(timezone.utc) - timedelta(hours=14 if moment == "matin" else 16)
    web, reseaux = await asyncio.gather(asyncio.to_thread(_collecter_web, depuis), _reseaux())
    d = {"t": time.time(), "moment": moment, **web, "reseaux": reseaux}
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(d, ensure_ascii=False))
    except OSError:
        pass
    return d


# ── fenêtres et texte ────────────────────────────────────────────────────────────────────────────────────────────────
def _carte(x: dict[str, Any]) -> dict[str, Any]:
    return {k: x[k] for k in ("titre", "source", "heure", "image", "lien", "resume", "video") if x.get(k)}


def panneaux(d: dict[str, Any], partie: str) -> list[dict[str, Any]]:
    p: list[dict[str, Any]] = []
    if partie == "monde":
        for rub, titre, zone in (("france", "France", "L"), ("europe", "Europe", "R"), ("monde", "Le monde", "L")):
            if d.get(rub):
                p.append({"type": "actus", "title": titre, "subtitle": "les titres du jour", "zone": zone, "items": [_carte(x) for x in d[rub]]})
        if d.get("videos"):
            v = d["videos"][0]
            p.append({"type": "video", "title": "La vidéo du jour", "subtitle": f"{v['source']} · {v['titre']}", "zone": "R",
                      "src": v["lien"], "muet": True})
        lignes = []
        for nom, r in (d.get("reseaux") or {}).items():
            lignes += [{"label": f"{nom} · {t}"} for t in r.get("notifs") or []] or [{"label": f"{nom} · {r.get('statut', '')}"}]
        if lignes:
            p.append({"type": "list", "title": "Vos réseaux", "subtitle": "Facebook · LinkedIn", "zone": "R", "items": lignes[:6]})
    else:
        if d.get("tech"):
            p.append({"type": "actus", "title": "Tech et IA", "zone": "L", "items": [_carte(x) for x in d["tech"]]})
        if d.get("hn"):
            p.append({"type": "actus", "title": "Hacker News", "subtitle": "la une", "zone": "R", "items": [_carte(x) for x in d["hn"]]})
        if d.get("neufs"):
            p.append({"type": "actus", "title": "Nouveaux projets", "subtitle": "les plus suivis de la semaine", "zone": "L",
                      "items": [_carte(x) for x in d["neufs"]]})
        if d.get("pour_lui"):
            p.append({"type": "actus", "title": "Dépôts pour vous", "subtitle": "vos sujets, 15 derniers jours", "zone": "R",
                      "items": [_carte(x) for x in d["pour_lui"]]})
    return p[:6]


def texte(d: dict[str, Any], partie: str) -> str:
    """Le résumé pour le cerveau : une ligne par rubrique, titres séparés par « ; »."""
    t = lambda xs: " ; ".join(f"{x['titre']} ({x['source']})" for x in xs)  # noqa: E731
    l = []
    if partie == "monde":
        for rub, nom in (("france", "France"), ("europe", "Europe"), ("monde", "Monde")):
            if d.get(rub):
                l.append(f"{nom} : {t(d[rub])}.")
        if d.get("videos"):
            l.append(f"Vidéo du jour (à l'écran, sans le son) : {d['videos'][0]['titre']} ({d['videos'][0]['source']}).")
        for nom, r in (d.get("reseaux") or {}).items():
            l.append(f"{nom} : " + (" ; ".join(r["notifs"]) if r.get("notifs") else r.get("statut", "rien")) + ".")
    else:
        for cle, nom in (("tech", "Tech et IA"), ("hn", "Hacker News"), ("neufs", "Nouveaux projets de la semaine"),
                         ("pour_lui", "Dépôts pour lui")):
            if d.get(cle):
                l.append(f"{nom} : " + " ; ".join(f"{x['titre']} ({x['source']}){' — ' + x['resume'] if x.get('resume') and cle in ('neufs', 'pour_lui') else ''}"
                                                  for x in d[cle]) + ".")
    if d.get("muettes"):
        l.append("Sources muettes : " + ", ".join(d["muettes"]) + ".")
    return "\n".join(l) or "Rien de neuf dans les sources."


def _scene(titre: str, p: list[dict[str, Any]]) -> None:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.modules.corps.interface.display_tools import _prepare

    prets = [x for x in (_prepare(q) for q in p) if not isinstance(x, str)]
    if prets:
        ui_hook.show("display", title=titre, subtitle=datetime.now().strftime("%d/%m · %H:%M"), mode="replace", panels=prets[:6])


@tool(
    "actus",
    "Les ACTUALITÉS en bref (« les infos », « quoi de neuf dans le monde ? », « les news tech », et dans le brief) : "
    "partie monde = les titres du jour en France, en Europe et dans le monde (avec images), la vidéo du jour (à "
    "l'écran, sans le son) et les notifications Facebook et LinkedIn du propriétaire ; partie tech = la tech et l'IA, "
    "la une de Hacker News, les nouveaux projets GitHub les plus suivis et les dépôts de ses sujets. Trois titres par "
    "rubrique, en fenêtres. Commente en une phrase par rubrique, seulement l'essentiel. Lecture seule.",
    {"type": "object", "properties": {"partie": {"type": "string", "enum": ["monde", "tech"]},
                                      "moment": {"type": "string", "enum": ["matin", "soir"]},
                                      "frais": {"type": "boolean"}}, "additionalProperties": False},
)
async def actus(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.corps.soi.brief_tools import moment_du_jour

    partie = str(a.get("partie") or "monde")
    moment = str(a.get("moment") or moment_du_jour())
    d = await collecter(moment, frais=bool(a.get("frais")))
    _scene("Le monde aujourd'hui" if partie == "monde" else "Tech, IA et projets", panneaux(d, partie))
    return _text(texte(d, partie) + "\n\n[Une phrase par rubrique, l'essentiel seulement ; ne lis pas tout.]")


@tool(
    "actus_lire",
    "Lire les actualités des dernières 24 heures en travail de fond, sans fenêtre : partie monde = les titres en France, "
    "en Europe et dans le monde ; partie tech = la tech et l'IA, la une de Hacker News, les nouveaux projets GitHub et les "
    "dépôts des sujets du propriétaire. Sources publiques seulement, lecture seule.",
    {"type": "object", "properties": {"partie": {"type": "string", "enum": ["monde", "tech"]}},
     "additionalProperties": False},
)
async def actus_lire(a: dict[str, Any]) -> dict[str, Any]:
    # La collecte du web seule : ni les notifications personnelles (navigateur de Jarvis), ni le cache du brief.
    d = await asyncio.to_thread(_collecter_web, datetime.now(timezone.utc) - timedelta(hours=24))
    return _text(texte({**d, "videos": []}, str(a.get("partie") or "monde")))


ACTUS_TOOLS = [actus, actus_lire]

__all__ = ["ACTUS_TOOLS", "collecter", "panneaux", "texte"]
