"""Boucle d'amélioration des projets (CDC §4.5, étude `docs/etudes/boucle-304.md`) : d'abord 304NotModified.

Jarvis lit l'activité de 304 sur le VPS, calcule ses chiffres en Python (sans LLM), écrit un rapport chiffré avec des
propositions P1..Pn dans Obsidian, et tient le registre des propositions (proposée → validée → PR ouverte → mergée /
refusée). Il propose ; il ne déploie jamais. Une proposition validée devient une consigne de l'atelier en mode protégé
(`studio` task : branche jarvis/<sujet>, Claude Code sans git ni docker, commit après le oui du propriétaire).

Collecte (lecture seule, GET uniquement) : UNE commande SSH (`dev_tools._ssh_base()`) ; c'est le VPS qui lit le jeton
dans son fichier d'environnement et appelle `/internal/domains`, `/internal/stats`, `/internal/requests`,
`/internal/feedback` de l'API privée. Le jeton ne quitte jamais le serveur : il n'est dans aucun argument local, aucun
journal, et même sur le VPS il passe à curl par l'entrée standard (absent de `ps`).

Confidentialité (CDC §3, point 5) : les lignes brutes (questions, réponses, commentaires) restent en mémoire le temps du
calcul et ne sont jamais écrites, ni sur le disque, ni dans Obsidian, ni dans la mémoire de Jarvis, ni dans un journal.
Seuls des agrégats par domaine sortent. Avant toute écriture, le texte passe par `memory_guard.sanitize` et un contrôle
refuse d'écrire s'il contient une suite de 6 mots tirée d'un texte d'utilisateur.

Module léger (sans le SDK de Claude) : le veilleur l'importe le lundi, hors de sa boucle. L'outil est `improve_tools.py`.

Variables (core/.env) :
  JARVIS_304_API_URL     adresse de l'API privée VUE DEPUIS LE VPS, ex. http://10.0.0.4:8304 (obligatoire : à relever
                         sur le VPS, l'étude ne la donne pas)
  JARVIS_304_ENV_FILE    fichier du VPS qui contient le jeton (défaut /etc/304notmodified.env)
  JARVIS_304_TOKEN_VAR   nom de la variable du jeton dans ce fichier (défaut ADMIN_TOKEN)
  JARVIS_304_JOURS       période analysée en jours (défaut 7)
  JARVIS_VPS_SSH_HOST / _USER / _KEY   la connexion SSH existante (dev_tools)
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis_core.socle.util._proc import _run
from jarvis_core.socle.util.texte import plier_ascii

logger = logging.getLogger("jarvis.ameliorations")

PROJET_304 = "304NotModified"
ETAT = Path.home() / ".local/state/jarvis/ameliorations.json"
PLAFOND = 500                                   # /internal/requests et /internal/feedback : 500 lignes au plus
EN_ATTENTE = ("proposée", "validée", "PR ouverte")
STATUTS = (*EN_ATTENTE, "mergée", "refusée")
_MARQUE = "##304 "
_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,39}")     # domaine, raison, problème : des codes, jamais du texte libre

# Seuils des propositions (réglables sans toucher au code).
def _seuil(nom: str, defaut: float) -> float:
    try:
        return float(os.environ.get(f"JARVIS_IMPROVE_{nom}", defaut))
    except ValueError:
        return defaut


# ── Collecte (par SSH, sur le VPS) ───────────────────────────────────────────────────────────────────────────────────

class CollecteImpossible(RuntimeError):
    """Collecte impossible (configuration, SSH, API) : le message ne contient jamais de donnée ni de jeton."""


def _jours() -> int:
    try:
        return max(1, min(90, int(os.environ.get("JARVIS_304_JOURS", "7"))))
    except ValueError:
        return 7


def commande_distante(jours: int | None = None) -> str:
    """Le script lancé SUR le VPS. Il ne contient pas le jeton : il le lit dans le fichier d'environnement du serveur
    et le passe à curl par l'entrée standard. GET uniquement (curl sans -X ni -d)."""
    api = os.environ.get("JARVIS_304_API_URL", "").strip().rstrip("/")
    if not api:
        raise CollecteImpossible("il manque JARVIS_304_API_URL (adresse privée de l'API 304 vue depuis le VPS, "
                                 "ex. http://10.0.0.4:8304) dans core/.env")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{2,5})?", api):
        raise CollecteImpossible("JARVIS_304_API_URL invalide (attendu : http://<ip ou hôte>:<port>)")
    envf = os.environ.get("JARVIS_304_ENV_FILE", "/etc/304notmodified.env").strip()
    var = os.environ.get("JARVIS_304_TOKEN_VAR", "ADMIN_TOKEN").strip()
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", envf) or ".." in envf:
        raise CollecteImpossible("JARVIS_304_ENV_FILE invalide (chemin absolu attendu)")
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}", var):
        raise CollecteImpossible("JARVIS_304_TOKEN_VAR invalide")
    j = max(1, min(90, int(jours))) if jours else _jours()
    chemins = (f"domains?days={j}", f"stats?days={j}", f"requests?limit={PLAFOND}", f"feedback?limit={PLAFOND}")
    lire = (f"T=$(sed -n -e 's/^export //' -e 's/^{var}=//p' {shlex.quote(envf)} 2>/dev/null | head -n 1 "
            "| tr -d \"\\\"'\\r\")")
    boucle = " ".join(
        f"echo {shlex.quote(_MARQUE + p)}; printf 'Authorization: Bearer %s\\n' \"$T\" "
        f"| curl -sS -f -m 25 -H @- {shlex.quote(api + '/internal/' + p)} 2>&1 || echo; echo;"
        for p in chemins)
    script = (f"{lire}; if [ -z \"$T\" ]; then echo {shlex.quote(_MARQUE + 'jeton-illisible')}; exit 3; fi; "
              f"{boucle} unset T; echo {shlex.quote(_MARQUE + 'fin')}")
    return f"sh -c {shlex.quote(script)}"          # quel que soit le shell de connexion du compte sur le VPS


async def collecter(jours: int | None = None) -> dict[str, Any]:
    """{domains, stats, requests, feedback} lus sur le VPS (en mémoire seulement). Lève CollecteImpossible."""
    from jarvis_core.modules.dev.projets.dev_tools import _ssh_base

    base = _ssh_base()
    if base is None:
        raise CollecteImpossible("VPS non configuré : il faut JARVIS_VPS_SSH_HOST (et une clé SSH) dans core/.env")
    code, out = await _run(*base, commande_distante(jours), timeout=120, limit=60_000_000)
    if _MARQUE + "jeton-illisible" in out:
        raise CollecteImpossible("le jeton d'administration de 304 est illisible sur le VPS pour l'utilisateur SSH de "
                                 "Jarvis (fichier d'environnement absent ou non lisible)")
    if _MARQUE + "fin" not in out:
        raise CollecteImpossible(f"la collecte sur le VPS n'a pas abouti (code {code})")
    sections: dict[str, str] = {}
    courant: str | None = None
    for ligne in out.splitlines():
        if ligne.startswith(_MARQUE):
            courant = ligne[len(_MARQUE):].split("?")[0].strip()
            sections[courant] = ""
        elif courant is not None:
            sections[courant] += ligne + "\n"
    donnees: dict[str, Any] = {"erreurs": []}
    for cle in ("domains", "stats", "requests", "feedback"):
        brut = sections.get(cle, "").strip()
        try:
            donnees[cle] = json.loads(brut)
        except ValueError:
            donnees[cle] = None
            m = re.search(r"error: (\d{3})", brut)        # « curl: (22) The requested URL returned error: 401 »
            donnees["erreurs"].append(f"/internal/{cle} : " + (f"HTTP {m.group(1)}" if m else "réponse illisible"))
    if donnees["requests"] is None and donnees["domains"] is None:
        raise CollecteImpossible("l'API privée de 304 n'a rien rendu d'exploitable (" + "; ".join(donnees["erreurs"]) + ")")
    return donnees


# ── Calculs (Python, sans LLM) ───────────────────────────────────────────────────────────────────────────────────────

def _liste(x: Any, *cles: str) -> list[dict[str, Any]]:
    if isinstance(x, list):
        return [r for r in x if isinstance(r, dict)]
    if isinstance(x, dict):
        for k in (*cles, "items", "data", "results", "rows"):
            if isinstance(x.get(k), list):
                return [r for r in x[k] if isinstance(r, dict)]
    return []


def _code(v: Any, defaut: str = "autre") -> str:
    s = str(v or "").strip()
    return s if _CODE.fullmatch(s) else defaut


def _num(v: Any) -> float | None:
    try:
        return float(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _pct(vals: list[float], p: float) -> float | None:
    """Percentile au rang le plus proche."""
    if not vals:
        return None
    import math

    s = sorted(vals)
    return s[max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))]


def _date(r: dict[str, Any]) -> float | None:
    for k in ("created_at", "ts", "timestamp", "date", "at", "time"):
        v = r.get(k)
        if isinstance(v, (int, float)):
            return float(v) / (1000 if v > 1e11 else 1)
        if isinstance(v, str) and v:
            try:
                return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
            except ValueError:
                continue
    return None


def _utile(f: dict[str, Any]) -> bool | None:
    for k in ("useful", "helpful", "utile", "is_useful"):
        if isinstance(f.get(k), bool):
            return f[k]
        if f.get(k) in (0, 1):
            return bool(f[k])
    v = str(f.get("rating") or f.get("verdict") or f.get("vote") or "").lower()
    if v in ("up", "useful", "utile", "yes", "oui", "+1", "1", "positive"):
        return True
    if v in ("down", "not_useful", "pas_utile", "no", "non", "-1", "negative", "useless"):
        return False
    return None


def _issue(f: dict[str, Any]) -> str:
    v = f.get("issue")
    return _code(v, "autre") if v else ""


def calculer(donnees: dict[str, Any], maintenant: float | None = None) -> dict[str, Any]:
    """Les agrégats par domaine et au total. Ne garde AUCUN texte d'utilisateur : seulement des nombres et des codes."""
    maintenant = maintenant or time.time()
    depuis = maintenant - _jours() * 86400
    reqs = _liste(donnees.get("requests"), "requests")
    fbs = _liste(donnees.get("feedback"), "feedback")
    tronque = {"requests": len(reqs) >= PLAFOND, "feedback": len(fbs) >= PLAFOND}
    reqs = [r for r in reqs if (_date(r) or maintenant) >= depuis]
    fbs = [f for f in fbs if (_date(f) or maintenant) >= depuis]
    dom_de_req: dict[str, str] = {}
    D: dict[str, dict[str, Any]] = {}

    def d(nom: str) -> dict[str, Any]:
        return D.setdefault(nom, {"n": 0, "hit": 0, "miss": 0, "unanswered": 0, "cout": 0.0, "lat": [],
                                  "raisons": {}, "utiles": 0, "pas_utiles": 0, "problemes": {}, "ttl": None})

    fournisseur_note = False
    integres: list[dict[str, Any]] = []          # retours portés par la requête elle-même (si /feedback est muet)
    for r in reqs:
        nom = _code(r.get("domain"), "inconnu")
        x = d(nom)
        if r.get("id") is not None:
            dom_de_req[str(r["id"])] = nom
        x["n"] += 1
        oc = str(r.get("outcome") or "").lower()
        if oc in ("hit", "miss", "unanswered"):
            x[oc] += 1
        if oc == "unanswered" or oc == "miss":
            raison = _code(r.get("reason"), "autre") if r.get("reason") else ""
            if raison:
                x["raisons"][raison] = x["raisons"].get(raison, 0) + 1
        if (c := _num(r.get("cost_eur"))) is not None:
            x["cout"] += c
        if (lat := _num(r.get("latency_ms"))) is not None:
            x["lat"].append(lat)
        fournisseur_note = fournisseur_note or any(k in r for k in ("provider", "fournisseur", "resolver"))
        fb = r.get("feedback")
        if isinstance(fb, dict):
            integres.append({**fb, "domain": nom})
    for f in fbs or integres:
        nom = f.get("domain")
        nom = _code(nom, "inconnu") if nom else dom_de_req.get(str(f.get("request_id")), "inconnu")
        x = d(nom)
        u = _utile(f)
        if u is True:
            x["utiles"] += 1
        elif u is False:
            x["pas_utiles"] += 1
            if p := _issue(f):
                x["problemes"][p] = x["problemes"].get(p, 0) + 1
    # /internal/domains couvre toute la période (pas de plafond) : il fait foi pour les comptes quand il existe.
    for row in _liste(donnees.get("domains"), "domains"):
        nom = _code(row.get("domain") or row.get("name"), "inconnu")
        x = d(nom)
        comptes = {k: _num(row.get(k)) for k in ("hit", "miss", "unanswered")}
        if all(v is not None for v in comptes.values()):
            for k, v in comptes.items():
                x[k] = int(v)
            x["n"] = max(x["n"], int(sum(comptes.values())))
        if (c := _num(row.get("cost_eur") or row.get("cost"))) is not None:
            x["cout"] = c
        x["ttl"] = _num(row.get("ttl") or row.get("ttl_s") or row.get("ttl_seconds"))
    domaines = {}
    for nom, x in sorted(D.items()):
        n = x["n"]
        retours = x["utiles"] + x["pas_utiles"]
        domaines[nom] = {
            "n": n, "hit": x["hit"], "miss": x["miss"], "unanswered": x["unanswered"],
            "cache": round(x["hit"] / n, 4) if n else None,
            "sans_reponse": round(x["unanswered"] / n, 4) if n else None,
            "cout": round(x["cout"], 4), "cout_par_requete": round(x["cout"] / n, 5) if n else None,
            "p50": _pct(x["lat"], 50), "p95": _pct(x["lat"], 95),
            "retours": retours, "utiles": x["utiles"], "pas_utiles": x["pas_utiles"],
            "pas_utile": round(x["pas_utiles"] / retours, 4) if retours else None,
            "raisons": dict(sorted(x["raisons"].items(), key=lambda kv: -kv[1])[:5]),
            "problemes": dict(sorted(x["problemes"].items(), key=lambda kv: -kv[1])[:5]),
            "ttl": x["ttl"],
        }
    toutes_lat = [v for x in D.values() for v in x["lat"]]
    n = sum(v["n"] for v in domaines.values())
    hit = sum(v["hit"] for v in domaines.values())
    una = sum(v["unanswered"] for v in domaines.values())
    retours = sum(v["retours"] for v in domaines.values())
    pas = sum(v["pas_utiles"] for v in domaines.values())
    cout = round(sum(v["cout"] for v in domaines.values()), 4)
    total = {"n": n, "hit": hit, "miss": sum(v["miss"] for v in domaines.values()), "unanswered": una,
             "cache": round(hit / n, 4) if n else None, "sans_reponse": round(una / n, 4) if n else None,
             "cout": cout, "cout_par_requete": round(cout / n, 5) if n else None,
             "p50": _pct(toutes_lat, 50), "p95": _pct(toutes_lat, 95),
             "retours": retours, "pas_utiles": pas, "pas_utile": round(pas / retours, 4) if retours else None}
    stats = donnees.get("stats") if isinstance(donnees.get("stats"), dict) else {}
    return {"jours": _jours(), "total": total, "domaines": domaines, "tronque": tronque,
            "lignes": {"requests": len(reqs), "feedback": len(fbs)},
            "fournisseur_par_requete": fournisseur_note,
            "stats_serveur": {k: v for k, v in stats.items() if isinstance(v, (int, float)) and _CODE.fullmatch(str(k))},
            "erreurs": list(donnees.get("erreurs") or [])}


def tendance(agr: dict[str, Any], avant: dict[str, Any] | None) -> dict[str, Any]:
    """Écarts avec l'analyse précédente : requêtes et coût en %, cache et sans réponse en points."""
    if not avant:
        return {}
    a, b = agr["total"], avant.get("total") or {}
    out: dict[str, Any] = {"depuis": avant.get("semaine")}
    for k in ("n", "cout"):
        if b.get(k):
            out[k] = round((a[k] - b[k]) / b[k] * 100, 1)
    for k in ("cache", "sans_reponse", "pas_utile"):
        if a.get(k) is not None and b.get(k) is not None:
            out[k] = round((a[k] - b[k]) * 100, 1)
    if a.get("p95") is not None and b.get("p95"):
        out["p95"] = round((a["p95"] - b["p95"]) / b["p95"] * 100, 1)
    return out


# ── Propositions ─────────────────────────────────────────────────────────────────────────────────────────────────────

_F_SOURCES = ["app/config.py (OFFICIAL_SOURCES, DOMAIN_GUIDANCE)", "tests/test_official_sources.py"]
_F_INTERNAL = ["app/main.py (routes /internal)", "app/store.py"]


def _pc(x: float | None) -> str:
    return "?" if x is None else f"{x * 100:.0f} %"


def proposer(agr: dict[str, Any]) -> list[dict[str, Any]]:
    """Règles simples, chiffrées, sans LLM. Chaque proposition a une clé (pour ne pas la reproposer tant qu'elle est
    ouverte), un titre, un constat, une cause probable, une correction et les fichiers du dépôt 304 si on les connaît."""
    out: list[dict[str, Any]] = []
    n_min = _seuil("MIN_REQUETES", 10)
    for nom, x in agr["domaines"].items():
        if nom == "inconnu":                                # rien d'actionnable sans domaine
            continue
        if x["n"] >= n_min and (x["sans_reponse"] or 0) >= _seuil("SEUIL_SANS_REPONSE", 0.10):
            raison = next(iter(x["raisons"]), "")
            lent = bool(re.search(r"timeout|delai|délai|slow", raison, re.I))
            out.append({
                "cle": f"sans_reponse|{nom}",
                "titre": f"Domaine {nom} : {_pc(x['sans_reponse'])} de questions sans réponse ({x['unanswered']} / {x['n']})",
                "constat": f"{x['unanswered']} requêtes sans réponse sur {x['n']} en {agr['jours']} jours"
                           + (f" ; raison la plus fréquente : « {raison} » ({x['raisons'][raison]})" if raison else "") + ".",
                "cause": ("le fournisseur de recherche dépasse le délai (raison de type timeout)" if lent else
                          "sources officielles insuffisantes ou consigne du domaine trop étroite"),
                "correction": ("revoir les délais du résolveur et l'ordre des fournisseurs pour ce domaine" if lent else
                               f"ajouter les sources officielles qui manquent au domaine {nom} et préciser sa consigne"),
                "fichiers": ["app/config.py (timeouts du résolveur)"] if lent else list(_F_SOURCES),
            })
        if x["retours"] >= _seuil("MIN_RETOURS", 5) and (x["pas_utile"] or 0) >= _seuil("SEUIL_PAS_UTILE", 0.20):
            pb = next(iter(x["problemes"]), "")
            out.append({
                "cle": f"pas_utile|{nom}",
                "titre": f"Domaine {nom} : {_pc(x['pas_utile'])} de retours « pas utile » ({x['pas_utiles']} / {x['retours']})",
                "constat": f"{x['pas_utiles']} retours « pas utile » sur {x['retours']}"
                           + (f" ; problème signalé le plus souvent : « {pb} » ({x['problemes'][pb]})" if pb else "") + ".",
                "cause": "réponses jugées incomplètes ou hors sujet pour ce domaine" + (f" (problème « {pb} »)" if pb else ""),
                "correction": f"reprendre la consigne du domaine {nom} (DOMAIN_GUIDANCE) et ses sources, avec un test",
                "fichiers": list(_F_SOURCES),
            })
        if x["n"] >= _seuil("MIN_REQUETES_CACHE", 20) and x["cache"] is not None and x["cache"] < _seuil("SEUIL_CACHE", 0.30):
            ttl = f" (TTL actuel : {int(x['ttl'])} s)" if x.get("ttl") else ""
            out.append({
                "cle": f"cache|{nom}",
                "titre": f"Domaine {nom} : cache à {_pc(x['cache'])} sur {x['n']} requêtes",
                "constat": f"{x['hit']} réponses servies par le cache sur {x['n']}{ttl}, coût {x['cout']:.2f} € sur la période.",
                "cause": "TTL trop court pour des réponses qui changent peu, ou questions proches non regroupées",
                "correction": f"allonger le TTL du domaine {nom} si ses sources changent peu, et mesurer le gain de coût",
                "fichiers": ["à localiser : réglage du TTL par domaine (app/config.py ou app/store.py)"],
            })
    t = agr["total"]
    if t["p95"] is not None and t["p95"] >= _seuil("SEUIL_P95_MS", 8000):
        out.append({
            "cle": "latence|p95",
            "titre": f"Latence p95 à {t['p95'] / 1000:.1f} s (p50 {(t['p50'] or 0) / 1000:.1f} s)",
            "constat": f"5 % des requêtes dépassent {t['p95'] / 1000:.1f} s sur {t['n']}.",
            "cause": "un fournisseur de recherche lent ; lequel ne peut être que déduit (il n'est pas enregistré par requête)",
            "correction": "revoir les délais du résolveur de secours et couper plus tôt le fournisseur le plus lent",
            "fichiers": ["app/config.py (timeouts)", "app/main.py"],
        })
    if not agr.get("fournisseur_par_requete") and t["n"]:
        out.append({
            "cle": "outil|fournisseur",
            "titre": "Enregistrer le fournisseur de recherche de chaque requête",
            "constat": "/internal/requests ne dit pas quel fournisseur a répondu : les latences et les échecs ne peuvent "
                       "pas être attribués.",
            "cause": "seul le type global du résolveur est connu (/internal/settings)",
            "correction": "ajouter le fournisseur utilisé à chaque requête enregistrée et l'exposer dans /internal/requests",
            "fichiers": list(_F_INTERNAL),
        })
    if agr["tronque"]["requests"] or agr["tronque"]["feedback"]:
        out.append({
            "cle": "outil|filtre_date",
            "titre": "Filtrer /internal/requests et /internal/feedback par date",
            "constat": f"l'analyse est tronquée : le plafond de {PLAFOND} lignes est atteint sur la période.",
            "cause": "pas de filtre par date sur ces deux routes",
            "correction": "ajouter un paramètre since (date) aux deux routes, en lecture seule, avec un test",
            "fichiers": list(_F_INTERNAL),
        })
    from jarvis_core.socle.securite.project_policy import _SENSITIVE

    for p in out:
        p["sensible"] = [k for k, rx in _SENSITIVE.items() if any(re.search(rx, f, re.I) for f in p["fichiers"])]
    return out


# ── État et registre (agrégats et propositions seulement : jamais de donnée d'utilisateur) ──────────────────────────

def lire_etat() -> dict[str, Any]:
    try:
        d = json.loads(ETAT.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _ecrire_etat(d: dict[str, Any]) -> None:
    ETAT.parent.mkdir(parents=True, exist_ok=True)
    tmp = ETAT.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(ETAT)


def _projet(d: dict[str, Any], projet: str) -> dict[str, Any]:
    return d.setdefault("projets", {}).setdefault(projet, {"propositions": []})


def derniere_analyse(projet: str = PROJET_304) -> float:
    return float((lire_etat().get("projets", {}).get(projet) or {}).get("derniere_analyse") or 0)


def propositions(projet: str | None = None, en_attente: bool = False) -> list[dict[str, Any]]:
    """Les propositions (tous projets si `projet` est vide), chacune avec son projet."""
    out = []
    for nom, p in (lire_etat().get("projets") or {}).items():
        if projet and nom.lower() != projet.lower():
            continue
        for x in p.get("propositions") or []:
            if not en_attente or x.get("statut") in EN_ATTENTE:
                out.append({**x, "projet": nom})
    return out


def nb_en_attente(projet: str) -> int:
    return sum(1 for x in propositions(projet) if x.get("statut") == "proposée")


def semaine(t: float | None = None) -> str:
    return datetime.fromtimestamp(t or time.time()).strftime("%G-S%V")


# ── Contrôle de confidentialité ──────────────────────────────────────────────────────────────────────────────────────

def _mots(s: str) -> list[str]:
    s = plier_ascii(str(s))
    return re.findall(r"[a-z0-9]+", s)


def _six(mots: list[str]) -> set[tuple[str, ...]]:
    return {tuple(mots[i:i + 6]) for i in range(len(mots) - 5)}


def empreintes_utilisateur(donnees: dict[str, Any]) -> set[tuple[str, ...]]:
    """Les suites de 6 mots des textes d'utilisateur (questions, réponses, commentaires), en mémoire seulement."""
    vus: set[tuple[str, ...]] = set()
    champs = ("question", "query", "answer", "response", "reponse", "comment", "commentaire", "text", "message")
    for r in _liste(donnees.get("requests"), "requests") + _liste(donnees.get("feedback"), "feedback"):
        for k in champs:
            if isinstance(r.get(k), str):
                vus |= _six(_mots(r[k]))
        if isinstance(r.get("feedback"), dict):
            for k in champs:
                if isinstance(r["feedback"].get(k), str):
                    vus |= _six(_mots(r["feedback"][k]))
    return vus


class FuiteRefusee(RuntimeError):
    pass


def _propre(texte: str, interdites: set[tuple[str, ...]]) -> str:
    """Le texte prêt à écrire : garde mémoire, puis refus s'il reprend 6 mots de suite d'un texte d'utilisateur."""
    from jarvis_core.socle.securite.memory_guard import sanitize

    texte = sanitize(texte, source="ameliorations")
    if interdites and _six(_mots(texte)) & interdites:
        raise FuiteRefusee("le rapport reprenait un texte d'utilisateur : rien n'est écrit")
    return texte


# ── Rapport Obsidian ─────────────────────────────────────────────────────────────────────────────────────────────────

def dossier(projet: str) -> Path | None:
    from jarvis_core.modules.memoire.memoire.notes_tools import _vault

    v = _vault()
    if v is None or not v.is_dir():
        return None
    return v / "Jarvis" / "Projets" / projet / "Améliorations"


def _ms(x: float | None) -> str:
    return "?" if x is None else f"{x:.0f} ms"


def _signe(x: float, unite: str) -> str:
    return f"{'+' if x >= 0 else '−'}{abs(x):g}{unite}"


def _registre_md(projet: str, props: list[dict[str, Any]]) -> str:
    lignes = [f"# {projet} · registre des propositions", "",
              "_Tenu par Jarvis (outil `improve`). Statuts : proposée → validée → PR ouverte → mergée / refusée. "
              "Aucun déploiement n'est jamais lancé par la boucle._", "",
              "| Id | Semaine | Proposition | Statut | Branche ou PR | Mis à jour |", "|---|---|---|---|---|---|"]
    for p in sorted(props, key=lambda x: int(x["id"][1:]), reverse=True):
        lien = p.get("pr") or (f"`{p['branche']}`" if p.get("branche") else "")
        lignes.append(f"| {p['id']} | {p.get('semaine', '')} | {p['titre']} | {p['statut']} | {lien} | "
                      f"{datetime.fromtimestamp(p.get('maj') or 0):%d/%m/%Y} |")
    return "\n".join(lignes) + "\n"


def rapport_md(projet: str, agr: dict[str, Any], nouvelles: list[dict[str, Any]], ouvertes: list[dict[str, Any]],
               tend: dict[str, Any], sem: str) -> str:
    t = agr["total"]
    L = [f"# {projet} · améliorations {sem}", "",
         f"_Analyse du {datetime.now():%d/%m/%Y à %H:%M}, sur les {agr['jours']} derniers jours. Chiffres agrégés par "
         "domaine : aucune question, réponse ni commentaire d'utilisateur n'est repris ici._", ""]
    if agr["tronque"]["requests"] or agr["tronque"]["feedback"]:
        quoi = " et ".join(k for k in ("requests", "feedback") if agr["tronque"][k])
        L += [f"> ⚠️ **Analyse tronquée** : /internal/{quoi} plafonne à {PLAFOND} lignes, la période en compte davantage. "
              "Latences, raisons et retours ne portent que sur les dernières lignes ; les comptes par domaine viennent "
              "de /internal/domains quand il répond.", ""]
    else:
        L += ["_Analyse complète : le plafond de 500 lignes n'est pas atteint._", ""]
    if agr["erreurs"]:
        L += ["> Routes en échec : " + " ; ".join(agr["erreurs"]), ""]
    L += ["## Chiffres", "",
          f"- Requêtes : {t['n']} (cache {t['hit']}, calculées {t['miss']}, sans réponse {t['unanswered']}) ; "
          f"taux de cache {_pc(t['cache'])} ; sans réponse {_pc(t['sans_reponse'])}",
          f"- Coût : {t['cout']:.2f} €" + (f" ({t['cout_par_requete'] * 1000:.1f} € pour 1 000 requêtes)" if t['cout_par_requete'] else ""),
          f"- Latence : p50 {_ms(t['p50'])}, p95 {_ms(t['p95'])}",
          f"- Retours : {t['retours']}, dont {t['pas_utiles']} « pas utile » ({_pc(t['pas_utile'])})"]
    if tend:
        morceaux = []
        for k, lib, u in (("n", "requêtes", " %"), ("cache", "cache", " pts"), ("sans_reponse", "sans réponse", " pts"),
                          ("pas_utile", "pas utile", " pts"), ("cout", "coût", " %"), ("p95", "p95", " %")):
            if k in tend:
                morceaux.append(f"{lib} {_signe(tend[k], u)}")
        L.append(f"- Tendance depuis {tend.get('depuis') or 'la dernière analyse'} : " + (", ".join(morceaux) or "stable"))
    L += ["", "## Par domaine", "",
          "| Domaine | Requêtes | Cache | Sans réponse | Pas utile | Coût | p50 | p95 | TTL |", "|---|---|---|---|---|---|---|---|---|"]
    for nom, x in sorted(agr["domaines"].items(), key=lambda kv: -kv[1]["n"]):
        L.append(f"| {nom} | {x['n']} | {_pc(x['cache'])} | {_pc(x['sans_reponse'])} | "
                 f"{_pc(x['pas_utile']) if x['retours'] else '–'} | {x['cout']:.2f} € | {_ms(x['p50'])} | {_ms(x['p95'])} | "
                 f"{int(x['ttl']) if x.get('ttl') else '–'} |")
    L += ["", "## Propositions", ""]
    if not nouvelles:
        L += ["Aucune nouvelle proposition.", ""]
    detail = nouvelles + [p for p in ouvertes if p.get("semaine") == sem]      # relancée dans la semaine : tout reste
    ouvertes = [p for p in ouvertes if p.get("semaine") != sem]
    for p in sorted(detail, key=lambda x: int(x["id"][1:])):
        L += [f"### {p['id']} · {p['titre']}", "",
              f"- **Constat** : {p['constat']}", f"- **Cause probable** : {p['cause']}",
              f"- **Correction proposée** : {p['correction']}",
              f"- **Fichiers du dépôt 304** : {', '.join(p['fichiers']) or 'à localiser'}",
              f"- **Facturation / auth / clés** : {', '.join(p['sensible']) if p['sensible'] else 'non'}",
              f"- **Statut** : {p['statut']} · « valide {p['id']} » lance le chantier (branche jarvis/…, Claude Code sans "
              "git, commit après ton oui) ; « refuse " + p['id'] + " » l'écarte.", ""]
    if ouvertes:
        L += ["Toujours ouvertes (semaines précédentes) : " + " ; ".join(f"{p['id']} ({p['statut']}) {p['titre']}" for p in ouvertes), ""]
    L += ["## Registre", "", "Voir [[Registre]] (statut de chaque proposition).", ""]
    return "\n".join(L)


# ── L'analyse complète ───────────────────────────────────────────────────────────────────────────────────────────────

async def analyser(projet: str = PROJET_304, *, annoncer: bool = True) -> dict[str, Any]:
    """Collecte, calculs, propositions, rapport et registre dans Obsidian, annonce par le bus d'évènements.
    Rend un résumé (agrégats et propositions). Lève CollecteImpossible ou FuiteRefusee."""
    if projet.lower() != PROJET_304.lower():
        raise CollecteImpossible(f"pas encore de collecteur pour {projet} : seul {PROJET_304} est branché")
    projet = PROJET_304
    donnees = await collecter()
    interdites = empreintes_utilisateur(donnees)
    agr = calculer(donnees)
    del donnees                                              # les lignes brutes ne vont pas plus loin
    etat = lire_etat()
    p = _projet(etat, projet)
    sem = semaine()
    tend = tendance(agr, p.get("precedente"))
    ouvertes_cles = {x["cle"]: x for x in p["propositions"] if x.get("statut") in EN_ATTENTE}
    num = max((int(x["id"][1:]) for x in p["propositions"]), default=0)
    maintenant = time.time()
    nouvelles: list[dict[str, Any]] = []
    for prop in proposer(agr):
        if prop["cle"] in ouvertes_cles:                   # déjà proposée et pas tranchée : on met le constat à jour
            ouvertes_cles[prop["cle"]].update(constat=prop["constat"], titre=prop["titre"], maj=maintenant)
            continue
        num += 1
        nouvelles.append({**prop, "id": f"P{num}", "statut": "proposée", "semaine": sem, "maj": maintenant,
                          "historique": [[maintenant, "proposée"]]})
    ouvertes = [x for x in p["propositions"] if x.get("statut") in EN_ATTENTE]
    texte = _propre(rapport_md(projet, agr, nouvelles, ouvertes, tend, sem), interdites)
    for x in nouvelles:                                      # les champs gardés passent aussi par le contrôle
        for k in ("titre", "constat", "cause", "correction"):
            x[k] = _propre(x[k], interdites).strip()
    registre = _propre(_registre_md(projet, p["propositions"] + nouvelles), interdites)
    note = None
    if (dos := dossier(projet)) is not None:
        dos.mkdir(parents=True, exist_ok=True)
        note = dos / f"{sem}.md"
        note.write_text(texte, encoding="utf-8")
        (dos / "Registre.md").write_text(registre, encoding="utf-8")
    p["propositions"].extend(nouvelles)
    p["derniere_analyse"] = maintenant
    p["semaine"] = sem
    p["tronque"] = agr["tronque"]
    p["precedente"] = {"semaine": sem, "total": agr["total"]}
    _ecrire_etat(etat)
    logger.info("améliorations %s · %s : %d requêtes, %d nouvelles propositions, %d ouvertes%s", projet, sem,
                agr["total"]["n"], len(nouvelles), len(ouvertes), " (tronquée)" if any(agr["tronque"].values()) else "")
    resume = {"projet": projet, "semaine": sem, "note": str(note.relative_to(dos.parents[3])) if note else None,
              "tronque": any(agr["tronque"].values()), "total": agr["total"], "tendance": tend,
              "nouvelles": [{"id": x["id"], "titre": x["titre"]} for x in nouvelles],
              "ouvertes": [{"id": x["id"], "statut": x["statut"], "titre": x["titre"]} for x in ouvertes],
              "erreurs": agr["erreurs"]}
    if annoncer:
        from .evenements import publier

        if nouvelles:
            phrase = (f"Le rapport d'amélioration de {projet} est prêt : {len(nouvelles)} proposition"
                      f"{'s' if len(nouvelles) > 1 else ''}, dont {nouvelles[0]['id']} : {nouvelles[0]['titre']}.")
        else:
            phrase = f"Le rapport d'amélioration de {projet} est prêt : rien de nouveau à proposer cette semaine."
        if resume["tronque"]:
            phrase += " L'analyse est tronquée à 500 lignes."
        publier("ameliorations", "rapport", phrase, priorite=2, cle=f"ameliorations|{projet}|{sem}|{len(nouvelles)}")
    return resume


# ── Validation, refus, suivi des PR ──────────────────────────────────────────────────────────────────────────────────

def trouver(projet: str, ident: str) -> dict[str, Any] | None:
    ident = "P" + re.sub(r"\D", "", ident or "")
    return next((x for x in propositions(projet) if x["id"] == ident), None)


def consigne(p: dict[str, Any]) -> str:
    """La proposition devenue consigne de l'atelier. Commence par l'id et le titre : la branche jarvis/<sujet> en vient."""
    return (f"{p['id']} {p['titre']}. Proposition de la boucle d'amélioration ({p.get('semaine', '')}), validée par le "
            f"propriétaire. Constat : {p['constat']} Cause probable : {p['cause']}. Correction demandée : "
            f"{p['correction']}. Fichiers probablement concernés : {', '.join(p['fichiers']) or 'à localiser'}. "
            "Ajoute ou adapte un test. Aucune vraie question ni réponse d'utilisateur dans le code ou les tests : "
            "exemples inventés seulement. Ne touche ni aux secrets, ni aux prix, quotas et plafonds, ni au routage de "
            "/internal.")


def changer_statut(projet: str, ident: str, statut: str, **champs: Any) -> dict[str, Any] | None:
    if statut not in STATUTS:
        raise ValueError(statut)
    etat = lire_etat()
    p = _projet(etat, projet)
    x = next((x for x in p["propositions"] if x["id"] == ident), None)
    if x is None:
        return None
    from jarvis_core.socle.securite.memory_guard import sanitize

    maintenant = time.time()
    x.update({k: sanitize(str(v), "ameliorations") if isinstance(v, str) else v for k, v in champs.items()})
    if x.get("statut") != statut:
        x.setdefault("historique", []).append([maintenant, statut])
    x["statut"], x["maj"] = statut, maintenant
    _ecrire_etat(etat)
    if (dos := dossier(projet)) is not None:
        dos.mkdir(parents=True, exist_ok=True)
        (dos / "Registre.md").write_text(_registre_md(projet, p["propositions"]), encoding="utf-8")
    return x


async def suivre_pr(projet: str) -> int:
    """Les propositions validées ou en PR : l'état de leur PR sur GitHub (gh). Rend le nombre de statuts changés."""
    suivies = [x for x in propositions(projet) if x.get("statut") in ("validée", "PR ouverte") and x.get("branche")]
    if not suivies:
        return 0
    owner = os.environ.get("JARVIS_GITHUB_OWNER") or __import__("jarvis_core.socle.config.foyer", fromlist=["github_owner"]).github_owner()
    if not owner:
        return 0
    n = 0
    for x in suivies:
        code, out = await _run("gh", "pr", "list", "-R", f"{owner}/{projet}", "--head", x["branche"], "--state", "all",
                               "--json", "state,url", "-L", "1", timeout=20, limit=4000)
        try:
            prs = json.loads(out) if code == 0 else []
        except ValueError:
            prs = []
        if not prs:
            continue
        etat = str(prs[0].get("state") or "").upper()
        statut = {"OPEN": "PR ouverte", "MERGED": "mergée", "CLOSED": "refusée"}.get(etat)
        if statut and statut != x["statut"]:
            changer_statut(projet, x["id"], statut, pr=str(prs[0].get("url") or ""))
            n += 1
    return n


__all__ = ["CollecteImpossible", "FuiteRefusee", "PROJET_304", "analyser", "calculer", "changer_statut", "collecter",
           "commande_distante", "consigne", "derniere_analyse", "nb_en_attente", "propositions", "proposer", "suivre_pr",
           "trouver"]
