"""``jarvis.data(source, query)`` : sources en lecture seule, requêtes en liste blanche.

Les secrets (clé SSH du VPS, jeton GitHub, accès IchiVol) ne quittent jamais ce
module : la page ne reçoit que les données mises en forme.

  ichivol          {"q": "portfolios"}                        portefeuilles VIRTUELS, positions, trades
  github           {"q": "repos"}
                   {"q": "pulls"|"runs"|"commits", "repo": "nom"}   dépôts du propriétaire uniquement
  304notmodified   {"q": "/chemin/public"}                    GET sur JARVIS_304_URL, chemins listés
                                                              dans JARVIS_304_PUBLIC_PATHS ; /internal/* refusé

Les réponses sont gardées 30 s en cache (un tableau qui se rafraîchit ne
martèle ni le VPS ni GitHub).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from typing import Any
from urllib import parse, request

from .capabilities import CapabilityError

CACHE_TTL = 30.0
MAX_BODY = 2**20
_cache: dict[str, tuple[float, Any]] = {}
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


def _q(query: Any) -> dict[str, Any]:
    if isinstance(query, str):
        return {"q": query}
    if isinstance(query, dict) and isinstance(query.get("q"), str):
        return query
    raise CapabilityError("bad_request", "requête attendue : {\"q\": \"...\"}")


# ── IchiVol ──────────────────────────────────────────────────────────────

async def _ichivol(query: Any) -> Any:
    q = _q(query)["q"]
    if q != "portfolios":
        raise CapabilityError("bad_query", "ichivol : seule la requête « portfolios » existe")
    from jarvis_core.modules.dev.finance.trading_tools import _read       # SSH vers le VPS, API interne du moteur

    return {"virtuel": True, "portefeuilles": await _read()}


# ── GitHub ───────────────────────────────────────────────────────────────

def _gh_owner() -> str:
    env = os.environ.get("JARVIS_GITHUB_OWNER", "").strip()
    if env:
        return env
    from jarvis_core.socle.config.foyer import github_owner

    return github_owner()


def _gh(path: str) -> Any:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "jarvis-os"}
    token = (os.environ.get("JARVIS_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with request.urlopen(request.Request(f"https://api.github.com{path}", headers=headers), timeout=12) as r:
        return json.loads(r.read(MAX_BODY))


def _github_sync(query: Any) -> Any:
    q = _q(query)
    owner = parse.quote(_gh_owner())
    if q["q"] == "repos":
        return [{"name": r["name"], "description": r.get("description"), "private": r.get("private"),
                 "language": r.get("language"), "updated_at": r.get("pushed_at"), "default_branch": r.get("default_branch"),
                 "open_issues": r.get("open_issues_count")}
                for r in _gh(f"/users/{owner}/repos?per_page=50&sort=pushed")]
    repo = q.get("repo")
    if not isinstance(repo, str) or not _REPO_RE.match(repo):
        raise CapabilityError("bad_query", "github : « repo » attendu (nom d'un dépôt du propriétaire)")
    base = f"/repos/{owner}/{parse.quote(repo)}"
    if q["q"] == "pulls":
        return [{"number": p["number"], "title": p["title"], "draft": p.get("draft"), "author": (p.get("user") or {}).get("login"),
                 "created_at": p.get("created_at"), "updated_at": p.get("updated_at"), "url": p.get("html_url")}
                for p in _gh(f"{base}/pulls?state=open&per_page=30")]
    if q["q"] == "runs":
        return [{"name": r.get("name"), "branch": r.get("head_branch"), "status": r.get("status"),
                 "conclusion": r.get("conclusion"), "created_at": r.get("created_at"), "url": r.get("html_url")}
                for r in _gh(f"{base}/actions/runs?per_page=15").get("workflow_runs", [])]
    if q["q"] == "commits":
        return [{"sha": c["sha"][:7], "message": (c.get("commit") or {}).get("message", "").split("\n")[0][:200],
                 "author": ((c.get("commit") or {}).get("author") or {}).get("name"),
                 "date": ((c.get("commit") or {}).get("author") or {}).get("date")}
                for c in _gh(f"{base}/commits?per_page=20")]
    raise CapabilityError("bad_query", "github : repos, pulls, runs ou commits")


async def _github(query: Any) -> Any:
    return await asyncio.to_thread(_github_sync, query)


# ── 304NotModified ───────────────────────────────────────────────────────

def _304_paths() -> list[str]:
    return [p.strip() for p in os.environ.get("JARVIS_304_PUBLIC_PATHS", "").split(",") if p.strip()]


def check_304_path(path: Any) -> str:
    """Chemin public autorisé, ou CapabilityError. Jamais /internal/*."""
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 300:
        raise CapabilityError("bad_query", "304notmodified : chemin absolu attendu")
    clean = parse.urlsplit(path)
    p = parse.unquote(clean.path)
    if ".." in p or "//" in p or "\\" in p or clean.netloc or clean.scheme:
        raise CapabilityError("forbidden", "chemin refusé")
    if p.lower().rstrip("/") == "/internal" or p.lower().startswith("/internal/"):
        raise CapabilityError("forbidden", "/internal/* n'est jamais exposé")
    allowed = _304_paths()
    if not any(p == a or (a.endswith("/") and p.startswith(a)) for a in allowed):
        raise CapabilityError("forbidden", "chemin absent de JARVIS_304_PUBLIC_PATHS")
    return path


def _304_sync(query: Any) -> Any:
    path = check_304_path(_q(query)["q"])
    base = os.environ.get("JARVIS_304_URL", "").strip().rstrip("/")
    if not base:
        raise CapabilityError("source_unavailable", "JARVIS_304_URL non configuré")
    with request.urlopen(request.Request(base + path, headers={"User-Agent": "jarvis-os", "Accept": "application/json"}),
                         timeout=12) as r:
        if r.geturl() and parse.urlsplit(r.geturl()).path.lower().startswith("/internal"):
            raise CapabilityError("forbidden", "redirection vers /internal refusée")
        body = r.read(MAX_BODY)
    try:
        return json.loads(body)
    except ValueError:
        return {"text": body.decode("utf-8", "replace")}


async def _304(query: Any) -> Any:
    return await asyncio.to_thread(_304_sync, query)


SOURCES = {"ichivol": _ichivol, "github": _github, "304notmodified": _304}


async def fetch(source: str, query: Any) -> Any:
    if source not in SOURCES:
        raise CapabilityError("unknown_source")
    key = f"{source}:{json.dumps(query, sort_keys=True, default=str)}"
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        data = await asyncio.wait_for(SOURCES[source](query), 90)
    except CapabilityError:
        raise
    except Exception as exc:  # noqa: BLE001  — le détail (hôte, chemin) reste côté serveur
        raise CapabilityError("source_unavailable", f"{source} indisponible") from exc
    _cache[key] = (time.monotonic(), data)
    return data
