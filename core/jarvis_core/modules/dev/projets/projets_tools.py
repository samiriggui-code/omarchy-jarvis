"""Le point sur les projets qui tournent (304NotModified, IchiVol, Autark) et la lecture du VPS sans mot de passe.

Deux outils en LECTURE SEULE, qui passent par la clé SSH de Jarvis (`dev_tools._ssh_base()`, BatchMode : jamais de
mot de passe demandé) :

  - `vps_lire` : l'état du VPS par une liste FERMÉE de commandes de lecture (conteneurs, journaux, erreurs, unités
    systemd, projets de /opt, disque). Aucune chaîne libre ne part au shell distant : seuls des noms validés.
    Redémarrer, corriger ou déployer reste à `vps` restart et `deploy` (critiques : voix et visage du propriétaire).
  - `projets_brief` : le brief détaillé des projets, en fenêtres dans l'interface. 304 : volume, nature et canal des
    requêtes, agents, requêtes répétées par un même agent, coût des recherches et ce qu'elles auraient rapporté,
    classement des demandes, spécialités à enrichir ou à créer, impressions laissées par les agents, passages
    (visites lues dans le journal d'accès de Traefik, celui de la page GoAccess). IchiVol : portefeuilles virtuels,
    le moteur trade-t-il, erreurs et clés suspectes dans les journaux. Autark : agents, missions, approbations.
    Pour chacun, l'état du dépôt local et de la CI.

Confidentialité (comme `ameliorations.py`) : questions et commentaires des agents ne vont qu'à l'ÉCRAN ; le cerveau
reçoit des agrégats. Rien n'est écrit sur le disque. Adresses IP tronquées, secrets masqués dans les lignes de journal.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text
from jarvis_core.socle.util.texte import ascii_puis_minuscules

PROJECTS = Path(os.environ.get("JARVIS_PROJECTS_ROOT", str(Path.home() / "Projects"))).expanduser()
_NOM = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._-]{0,79}")
_SECRET = re.compile(r"(pass(word)?|secret|token|api[_-]?key|private|bearer|authorization)\s*[:=]\s*\S+", re.I)
_ERREUR = r"error|exception|traceback|critical|fatal|panic"
# Clé qui fonctionne mal : refus HTTP 401/403/429 (pas un « 403 buffers » de Postgres), clé invalide, expirée, plafonnée.
_CLE = (r"(http|status|code|error|response|openrouter|api)[^0-9\n]{0,4}(401|403|429)\b|\b(401|403|429) (unauthori[sz]ed|forbidden|too many)|"
        r"unauthori[sz]ed|invalid[^\n]{0,20}(api|key|token|signature)|key limit|limit exceeded|api[ _-]?key[^\n]{0,20}"
        r"(invalid|missing|expired|refus)|expired|rate[ _-]?limit|quota|insufficient[ _](funds|credits|balance)")

# Où vit chaque projet : dépôt local, dépôt GitHub, et ce qui tourne sur le VPS (conteneurs ou unités systemd).
PROJETS: dict[str, dict[str, Any]] = {
    "304": {"nom": "304NotModified", "depot": "304NotModified", "unites": ("304notmodified", "304notmodified-mcp",
                                                                          "304notmodified-admin")},
    "ichivol": {"nom": "IchiVol", "depot": "IchiVol", "conteneurs": "ichivol"},
    "autark": {"nom": "Autark", "depot": "autark"},
}


_IPV4 = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3})\.\d{1,3}\b")


def _masque(ligne: str, n: int = 200) -> str:
    """Ligne de journal montrable : secrets masqués, adresses IP tronquées."""
    return _IPV4.sub(r"\1.x", _SECRET.sub(lambda m: m.group(1) + "=••••", ligne))[:n]


def _ip(ip: str) -> str:
    """Adresse tronquée : assez pour reconnaître un visiteur qui revient, pas pour le désigner."""
    if ":" in ip:
        return ":".join(ip.split(":")[:3]) + ":…"
    p = ip.split(".")
    return ".".join(p[:3]) + ".x" if len(p) == 4 else "?"


def _norm(q: str) -> str:
    q = ascii_puis_minuscules(q or "")
    return re.sub(r"\W+", " ", q).strip()


def _court(s: Any, n: int = 90) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _eur(v: Any) -> str:
    try:
        return f"{float(v):.2f} €" if abs(float(v)) >= 1 else f"{float(v):.4f} €"
    except (TypeError, ValueError):
        return "—"


async def _ssh(remote: str, *, timeout: float = 60, limit: int = 200_000, stdin: str | None = None) -> tuple[int, str]:
    from jarvis_core.modules.dev.projets.dev_tools import _ssh_base

    base = _ssh_base()
    if base is None:
        return 2, "VPS non configuré : il faut JARVIS_VPS_SSH_HOST (et la clé SSH de Jarvis) dans core/.env."
    if stdin is None:
        return await _run(*base, remote, timeout=timeout, limit=limit)
    proc = await asyncio.create_subprocess_exec(*base, remote, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(stdin.encode()), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        return 124, "timeout"
    return proc.returncode or 0, out.decode(errors="replace")[-limit:]


# ── vps_lire : liste fermée de commandes de lecture ──────────────────────────────────────────────────────────────────

def commande_lecture(action: str, service: str = "", heures: int = 24, lignes: int = 80) -> str:
    """La commande distante d'une action de `vps_lire`. Lève ValueError sur une action ou un nom invalide.
    Aucune commande n'écrit : docker ps/inspect/logs/stats/system df, systemctl status/show, journalctl, git log/status."""
    heures, lignes = max(1, min(int(heures), 168)), max(5, min(int(lignes), 300))
    s = service.strip()
    if s and not _NOM.fullmatch(s):
        raise ValueError("nom de service invalide")
    q = shlex.quote(s)
    if action == "etat":
        return ("uptime; echo; free -m; echo; df -h / /opt 2>/dev/null; echo; echo '## conteneurs'; "
                "docker ps -a --format '{{.Names}}|{{.Status}}|{{.Image}}'; echo; echo '## unités en échec'; "
                "systemctl --failed --no-legend --no-pager")
    if action == "conteneur":
        if not s:
            raise ValueError("il faut le nom du conteneur (`service`)")
        return (f"docker inspect -f '{{{{.State.Status}}}} depuis {{{{.State.StartedAt}}}} · redémarrages "
                f"{{{{.RestartCount}}}}{{{{if .State.Health}}}} · santé {{{{.State.Health.Status}}}}{{{{end}}}}' {q}; "
                f"docker stats --no-stream --format '{{{{.CPUPerc}}}} CPU · {{{{.MemUsage}}}}' {q}; echo; "
                f"docker logs --since {heures}h --tail {lignes} {q} 2>&1")
    if action == "unite":
        if not s:
            raise ValueError("il faut le nom de l'unité systemd (`service`)")
        return (f"systemctl status --no-pager -n 0 {q}; echo; "
                f"journalctl -u {q} --since '-{heures}h' -n {lignes} --no-pager -o short-iso")
    if action == "erreurs":
        grep = f"grep -iE {shlex.quote(_ERREUR)}"
        if s:   # un conteneur, sinon une unité systemd du même nom
            return (f"if docker inspect {q} >/dev/null 2>&1; then docker logs --since {heures}h {q} 2>&1; "
                    f"else journalctl -u {q} --since '-{heures}h' --no-pager -o cat; fi | {grep} | tail -n {lignes}")
        return (f"for c in $(docker ps -a --format '{{{{.Names}}}}'); do "
                f"n=$(docker logs --since {heures}h \"$c\" 2>&1 | {grep} -c); [ \"$n\" -gt 0 ] && echo \"$n $c\"; "
                "done | sort -rn | head -n 25")
    if action == "projets":
        return ("for d in /opt/*/; do [ -d \"$d.git\" ] || continue; g=\"git -c safe.directory=* -C $d\"; "
                "echo \"$(basename $d) | $($g rev-parse --abbrev-ref HEAD) | $($g log -1 --format='%h %cr · %s') | "
                "$($g status --porcelain | wc -l) fichier(s) modifié(s)\"; done")
    if action == "disque":
        return "df -h /; echo; du -sh /opt/* 2>/dev/null | sort -rh | head -n 20; echo; docker system df"
    raise ValueError("action inconnue")


@tool(
    "vps_lire",
    "LIRE le VPS de production SANS mot de passe (clé SSH de Jarvis, lecture seule, liste fermée de commandes) : "
    "pour TOUTE question d'état sur le serveur ou sur un projet qui y tourne, utilise cet outil, JAMAIS terminal "
    "(qui demande le mot de passe). action : etat (charge, mémoire, disque, tous les conteneurs, unités en échec) ; "
    "conteneur (`service` = nom du conteneur : état, redémarrages, santé, CPU/mémoire, journal) ; unite (`service` = "
    "unité systemd, ex. 304notmodified : état et journal) ; erreurs (`service` vide = combien de lignes d'erreur par "
    "conteneur ; sinon les lignes d'erreur de ce conteneur ou de cette unité) ; projets (dépôts de /opt : branche, "
    "dernier commit, fichiers modifiés) ; disque (place prise par projet, Docker). `heures` (1-168, défaut 24), "
    "`lignes` (5-300, défaut 80). Ne corrige et ne redémarre RIEN : un redémarrage passe par vps restart, une mise en "
    "ligne par deploy, et seulement si le propriétaire le demande lui-même. Une correction de code se fait dans le "
    "dossier local du projet (studio task), jamais sur le VPS. Secrets masqués ; ne lis jamais une ligne de journal "
    "à voix haute, résume.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["etat", "conteneur", "unite", "erreurs", "projets", "disque"]},
        "service": {"type": "string"}, "heures": {"type": "integer"}, "lignes": {"type": "integer"}},
     "required": ["action"], "additionalProperties": False},
)
async def vps_lire(a: dict[str, Any]) -> dict[str, Any]:
    action = str(a.get("action") or "")
    try:
        remote = commande_lecture(action, str(a.get("service") or ""), int(a.get("heures") or 24),
                                  int(a.get("lignes") or 80))
    except ValueError as exc:
        return _text(str(exc), error=True)
    code, out = await _ssh(f"sh -c {shlex.quote(remote)}", timeout=90, limit=14_000)
    texte = "\n".join(_masque(l, 300) for l in out.strip().splitlines())
    return _text(texte or f"rien (code {code})", error=code not in (0, 1) and not texte)


# ── Collectes du brief ───────────────────────────────────────────────────────────────────────────────────────────────

# Cadres de trace Python et lignes de suite : ils répètent l'erreur sans en dire la cause.
_CADRES = r"^\s|^(raise |File |Traceback|The above exception|\(Background on|During handling)"
# Horodatage en tête de ligne (docker logs --timestamps, journalctl -o short-iso) et préfixe « hôte unité[pid]: ».
_HORO = r"s/^[0-9]{4}-[0-9-]+T[0-9:.]+(Z|[+-][0-9:]{4,5})? //; s/^[^ ]+ [^ ]+\[[0-9]+\]: //"


def _script_sante(projet: dict[str, Any], heures: int = 24) -> str | None:
    """Sur le VPS : pour chaque conteneur (ou unité) du projet, état, nombre de lignes d'erreur (hors cadres de trace),
    heure de la dernière, causes regroupées par fréquence, lignes de clés suspectes. Sections « ##X nom »."""
    err, cle, cadres, horo = (shlex.quote(x) for x in (_ERREUR, _CLE, _CADRES, _HORO))
    if prefixe := projet.get("conteneurs"):
        liste = f"$(docker ps -a --format '{{{{.Names}}}}' | grep -E {shlex.quote('^' + prefixe)})"
        etat = ("docker inspect -f '{{.State.Status}}|{{.State.StartedAt}}|{{.RestartCount}}|"
                "{{if .State.Health}}{{.State.Health.Status}}{{end}}' \"$c\"")
        logs = f"docker logs --timestamps --since {heures}h \"$c\" 2>&1"
    elif unites := projet.get("unites"):
        liste = " ".join(shlex.quote(u) for u in unites)
        etat = "systemctl show -p ActiveState,SubState,NRestarts,ActiveEnterTimestamp --value \"$c\" | paste -sd'|'"
        logs = f"journalctl -u \"$c\" --since '-{heures}h' --no-pager -o short-iso"
    else:
        return None
    return (f"for c in {liste}; do echo \"##C $c\"; {etat}; L=$({logs}); "
            f"F=$(printf '%s\\n' \"$L\" | grep -iE {err}); G=$(printf '%s\\n' \"$F\" | sed -E {horo} | grep -vE {cadres}); "
            f"echo \"##N $c\"; printf '%s\\n' \"$G\" | grep -c .; "
            f"echo \"##T $c\"; printf '%s\\n' \"$F\" | tail -n 1 | cut -c1-19; "
            f"echo \"##E $c\"; printf '%s\\n' \"$G\" | grep . | cut -c1-170 | sort | uniq -c | sort -rn | head -n 4; "
            f"echo \"##K $c\"; printf '%s\\n' \"$L\" | sed -E {horo} | grep -iE {cle} | cut -c1-170 | sort | uniq -c "
            f"| sort -rn | head -n 3; done")


def lire_sante(sortie: str) -> list[dict[str, Any]]:
    """Les sections de `_script_sante` → [{nom, etat, erreurs_24h, derniere_erreur, dernieres_erreurs (causes,
    les plus fréquentes d'abord, « 43× … »), cles_suspectes}]."""
    par: dict[str, dict[str, Any]] = {}
    courant: tuple[str, str] | None = None
    for ligne in sortie.splitlines():
        m = re.fullmatch(r"##([CNTEK]) (\S+)", ligne.strip())
        if m:
            courant = (m.group(1), m.group(2))
            par.setdefault(m.group(2), {"nom": m.group(2), "etat": "", "erreurs_24h": 0, "derniere_erreur": "",
                                        "dernieres_erreurs": [], "cles_suspectes": []})
            continue
        if courant is None or not ligne.strip():
            continue
        kind, nom = courant
        d = par[nom]
        if kind == "C":
            d["etat"] = ligne.strip()[:120]
        elif kind == "N":
            d["erreurs_24h"] = int(ligne.strip()) if ligne.strip().isdigit() else 0
        elif kind == "T":
            d["derniere_erreur"] = ligne.strip().replace("T", " ")[:16]
        else:
            n, _, texte = ligne.strip().partition(" ")
            texte = _masque(f"{n}× {texte.strip()}" if n.isdigit() else ligne.strip(), 180)
            d["dernieres_erreurs" if kind == "E" else "cles_suspectes"].append(texte)
    return list(par.values())


# Lecture du journal d'accès de Traefik (celui de la page GoAccess), filtré sur 304. Ce code tourne SUR le VPS (envoyé
# à `python3 -`) et, pour les tests, ici (`passages_lib()`). Formats : JSON (Traefik 3, `request_User-Agent` et
# `request_Referer` quand accessLog.fields.headers les garde ; les anciennes lignes sans eux sont comptées à part) et
# common (CLF de Traefik, qui n'a pas l'hôte : filtre sur le nom du routeur). Du Referer, seul l'HÔTE sort : un chemin
# ou une requête peut porter un jeton.
_PASSAGES_LIB = r'''
import json, re, collections
from datetime import datetime, timezone
from urllib.parse import urlsplit

AGENTS_IA = (("claude-user", "Claude (Anthropic)"), ("claude-searchbot", "Claude (Anthropic)"), ("claudebot", "Claude (Anthropic)"),
             ("claude", "Claude (Anthropic)"), ("anthropic", "Claude (Anthropic)"), ("chatgpt", "ChatGPT (OpenAI)"),
             ("gptbot", "OpenAI"), ("oai-searchbot", "OpenAI"), ("openai", "OpenAI"), ("perplexity", "Perplexity"),
             ("google-extended", "Gemini (Google)"), ("gemini", "Gemini (Google)"), ("mistral", "Mistral"),
             ("cohere", "Cohere"), ("bytespider", "ByteDance"), ("ccbot", "Common Crawl"), ("cursor", "Cursor"),
             ("copilot", "Copilot"), ("amazonbot", "Amazon"), ("meta-externalagent", "Meta"), ("duckassist", "DuckDuckGo"),
             ("youbot", "You.com"), ("manus", "Manus"), ("windsurf", "Windsurf"), ("cline", "Cline"))
ROBOTS = (("googlebot", "Googlebot"), ("bingbot", "Bingbot"), ("yandex", "Yandex"), ("baiduspider", "Baidu"),
          ("duckduckbot", "DuckDuckGo"), ("applebot", "Applebot"), ("ahrefs", "Ahrefs"), ("semrush", "Semrush"),
          ("mj12bot", "Majestic"), ("dotbot", "Moz"), ("petalbot", "Petal"), ("censys", "Censys"), ("zgrab", "zgrab"),
          ("masscan", "masscan"), ("nmap", "nmap"), ("expanse", "Palo Alto Expanse"))
OUTILS = (("curl", "curl"), ("wget", "wget"), ("python-requests", "python-requests"), ("python-httpx", "httpx"),
          ("httpx", "httpx"), ("aiohttp", "aiohttp"), ("go-http-client", "Go"), ("undici", "Node.js"),
          ("node-fetch", "Node.js"), ("node", "Node.js"), ("axios", "axios"), ("okhttp", "okhttp"), ("java/", "Java"),
          ("libwww", "libwww"), ("postman", "Postman"), ("insomnia", "Insomnia"))
NAVIGATEURS = (("edg/", "Edge"), ("opr/", "Opera"), ("firefox", "Firefox"), ("chrome", "Chrome"), ("safari", "Safari"))
_MCP = re.compile(r"\bmcp\b|mcp[-_/]", re.I)


def categorie_ua(ua):
    """(catégorie, famille) d'un User-Agent. None = ligne ancienne, l'en-tête n'était pas journalisé."""
    if ua is None:
        return ("non journalisé", "—")
    u = ua.strip().lower()
    if not u or u == "-":
        return ("vide", "—")
    for cle, nom in AGENTS_IA:
        if cle in u:
            return ("agent IA", nom)
    if _MCP.search(u):
        return ("agent IA", "client MCP")
    for cle, nom in ROBOTS:
        if cle in u:
            return ("robot", nom)
    if re.search(r"bot\b|crawl|spider|scan", u):
        return ("robot", "autre robot")
    for cle, nom in OUTILS:
        if cle in u:
            return ("outil / script", nom)
    if u.startswith("mozilla"):
        for cle, nom in NAVIGATEURS:
            if cle in u:
                return ("navigateur", nom)
        return ("navigateur", "autre")
    return ("autre", u.split("/")[0][:30])


def hote_referer(ref, host):
    """L'hôte d'un Referer, rien d'autre. None = non journalisé."""
    if ref is None:
        return None
    r = ref.strip()
    if not r or r == "-":
        return "(direct)"
    try:
        h = (urlsplit(r if "//" in r else "//" + r).hostname or "").lower()
    except ValueError:
        return "(illisible)"
    if not h:
        return "(illisible)"
    return "(interne)" if h == host or h.endswith("." + host) else h[:60]


_CLF = re.compile(r'^(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+)[^"]*" (\d{3}) \S+ "((?:[^"\\]|\\.)*)" "((?:[^"\\]|\\.)*)" \d+ "([^"]*)"')


def lire_ligne(line, host, routeur):
    """Une ligne du journal → {ts, hote, methode, chemin, ip, statut, ua, ref} si elle concerne 304, sinon None."""
    line = line.strip()
    if line.startswith("{"):
        try:
            d = json.loads(line)
        except ValueError:
            return None
        h = (d.get("RequestHost") or "").lower().split(":")[0]
        if not (h == host or h.endswith("." + host)):
            return None
        try:
            ts = datetime.strptime((d.get("StartUTC") or "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return None
        return {"ts": ts, "hote": h, "methode": d.get("RequestMethod") or "", "chemin": d.get("RequestPath") or "",
                "ip": d.get("ClientHost") or (d.get("ClientAddr") or "").rsplit(":", 1)[0],
                "statut": d.get("DownstreamStatus"), "ua": d.get("request_User-Agent"), "ref": d.get("request_Referer")}
    m = _CLF.match(line)
    if not m or not m.group(8).startswith(routeur):
        return None
    try:
        ts = datetime.strptime(m.group(2), "%d/%b/%Y:%H:%M:%S %z").timestamp()
    except ValueError:
        return None
    return {"ts": ts, "hote": host, "methode": m.group(3), "chemin": m.group(4), "ip": m.group(1),
            "statut": int(m.group(5)), "ua": m.group(7), "ref": m.group(6)}


def agreger(lignes, host, routeur, since):
    C = collections.Counter
    paths, ips, status, per_day, hosts = C(), C(), C(), C(), C()
    familles, uas, cats, refs, jour_cat = C(), C(), C(), C(), collections.defaultdict(C)
    n = sans = 0
    for line in lignes:
        d = lire_ligne(line, host, routeur)
        if d is None or d["ts"] < since:
            continue
        n += 1
        jour = datetime.fromtimestamp(d["ts"], timezone.utc).strftime("%d/%m")
        hosts[d["hote"]] += 1
        paths[d["methode"] + " " + d["chemin"].split("?")[0][:80]] += 1
        ips[d["ip"]] += 1
        status[str(d["statut"] or "?")[:1] + "xx"] += 1
        per_day[jour] += 1
        cat, fam = categorie_ua(d["ua"])
        cats[cat] += 1
        jour_cat[jour][cat] += 1
        if d["ua"] is None:
            sans += 1
        else:
            familles[(fam, cat)] += 1
            uas[(" ".join(d["ua"].split())[:90] or "(vide)", cat)] += 1
        r = hote_referer(d["ref"], host)
        if r is not None:
            refs[r] += 1
    return {"total": n, "visiteurs": len(ips), "hotes": hosts.most_common(6), "chemins": paths.most_common(15),
            "ips": ips.most_common(10), "statuts": dict(status), "par_jour": sorted(per_day.items()),
            "sans_entetes": sans, "categories": dict(cats),
            "agents": [[f, c, k] for (f, c), k in familles.most_common(12)],
            "user_agents": [[u, c, k] for (u, c), k in uas.most_common(10)],
            "referers": refs.most_common(12),
            "par_jour_categories": {j: dict(v) for j, v in sorted(jour_cat.items())}}
'''

_PASSAGES = _PASSAGES_LIB + r'''
import sys, time
host, days, path, routeur = sys.argv[1].lower(), float(sys.argv[2]), sys.argv[3], sys.argv[4]
try:
    f = open(path, errors="replace")
except OSError as e:
    print(json.dumps({"erreur": str(e)[:120]})); sys.exit(0)
print(json.dumps(agreger(f, host, routeur, time.time() - days * 86400)))
'''


def passages_lib() -> dict[str, Any]:
    """Les fonctions de lecture du journal, chargées ici (tests) comme sur le VPS."""
    ns: dict[str, Any] = {}
    exec(compile(_PASSAGES_LIB, "passages_lib", "exec"), ns)    # noqa: S102 — notre propre code, constant
    return ns


async def _passages(jours: int) -> dict[str, Any]:
    host = os.environ.get("JARVIS_304_HOST", "304notfound.com").strip().lower()
    journal = os.environ.get("JARVIS_ACCESS_LOG", "/opt/goaccess/logs/access.json").strip()
    routeur = os.environ.get("JARVIS_304_ROUTEUR", "nm304").strip()     # format common : routeurs nm304-*@file
    if (not re.fullmatch(r"[a-z0-9.-]{3,80}", host) or not re.fullmatch(r"/[A-Za-z0-9_./-]+", journal)
            or ".." in journal or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,40}", routeur)):
        return {"erreur": "JARVIS_304_HOST, JARVIS_ACCESS_LOG ou JARVIS_304_ROUTEUR invalide"}
    code, out = await _ssh(f"python3 - {shlex.quote(host)} {jours} {shlex.quote(journal)} {shlex.quote(routeur)}",
                           stdin=_PASSAGES, timeout=90, limit=60_000)
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"erreur": f"journal d'accès illisible (code {code})"}
    d["ips"] = [[_ip(ip), c] for ip, c in d.get("ips") or []]
    return d


async def _depot(nom: str) -> dict[str, Any]:
    from jarvis_core.modules.dev.projets.dev_tools import OWNER, _gh

    d = PROJECTS / nom
    out: dict[str, Any] = {}
    if (d / ".git").exists():
        _, br = await _run("git", "-C", str(d), "rev-parse", "--abbrev-ref", "HEAD", limit=200)
        _, last = await _run("git", "-C", str(d), "log", "-1", "--format=%h %cr · %s", limit=400)
        _, st = await _run("git", "-C", str(d), "status", "--porcelain", limit=50_000)
        out = {"branche": br.strip(), "dernier_commit": _court(last.strip(), 100),
               "fichiers_modifies": len([l for l in st.splitlines() if l.strip()])}
    ok, runs = await _gh("run", "list", "-R", f"{OWNER}/{nom}", "-L", "1", "--json", "workflowName,conclusion,status")
    try:
        r = json.loads(runs)[0] if ok else None
        out["ci"] = f"{r['workflowName']} : {r.get('conclusion') or r.get('status')}" if r else "—"
    except (ValueError, IndexError, KeyError, TypeError):
        out["ci"] = "—"
    return out


async def _sante(cle: str) -> list[dict[str, Any]]:
    script = _script_sante(PROJETS[cle])
    if script is None:
        return []
    code, out = await _ssh(f"sh -c {shlex.quote(script)}", timeout=90, limit=100_000)
    return lire_sante(out) if code in (0, 1) else [{"nom": "VPS", "etat": _court(out, 120), "erreurs_24h": 0,
                                                    "dernieres_erreurs": [], "cles_suspectes": []}]


# ── 304 : calculs (Python, sans LLM) ─────────────────────────────────────────────────────────────────────────────────

_VIDE = {"questions_repetees": 0, "requetes_en_trop": 0, "servies_par_la_memoire": 0, "cout_eur": 0.0}


def analyse_304(donnees: dict[str, Any], jours: int, maintenant: float | None = None) -> dict[str, Any]:
    """Tout le brief de 304 depuis la collecte de `ameliorations.collecter()`. `ecran` contient les textes (questions,
    commentaires) ; le reste n'est que chiffres et codes."""
    from jarvis_core.brain.ameliorations import _date, _liste, _num, _utile

    now = maintenant or time.time()
    since = now - jours * 86400
    st = donnees.get("stats") if isinstance(donnees.get("stats"), dict) else {}
    eco = st.get("economics") or {}
    outc = st.get("outcomes") or {}
    reqs = [r for r in _liste(donnees.get("requests"), "requests")
            if (_date(r) or _num(r.get("ts")) or 0) >= since]

    # Requêtes répétées par un même agent : même question (normalisée), même client.
    paires: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in reqs:
        agent = str(r.get("client") or "inconnu")
        paires[(agent, _norm(str(r.get("question") or "")))].append(r)
    repet = []
    par_agent: dict[str, dict[str, Any]] = defaultdict(lambda: {"questions_repetees": 0, "requetes_en_trop": 0,
                                                                "servies_par_la_memoire": 0, "cout_eur": 0.0})
    for (agent, _q), rs in paires.items():
        if len(rs) < 2:
            continue
        en_trop = rs[:-1]           # la plus ancienne était nécessaire ; les suivantes sont des répétitions
        a = par_agent[agent]
        a["questions_repetees"] += 1
        a["requetes_en_trop"] += len(en_trop)
        a["servies_par_la_memoire"] += sum(1 for r in en_trop if r.get("outcome") == "hit")
        a["cout_eur"] += sum(_num(r.get("cost_eur")) or 0.0 for r in en_trop)
        repet.append((len(rs), agent, rs[0].get("question"), rs[0].get("domain")))
    repet.sort(key=lambda x: -x[0])

    # Spécialités : enrichir, pré-remplir ou créer.
    domaines = _liste(donnees.get("domains"), "domains")
    total = int(st.get("requests") or sum(int(d.get("requests") or 0) for d in domaines))
    specs = []
    for d in domaines:
        n = int(d.get("requests") or 0)
        if not n:
            continue
        sans = int(d.get("unanswered") or 0)
        fb, utile = int(d.get("feedback") or 0), int(d.get("useful") or 0)
        conseils = []
        if not d.get("specialty") and (n >= 5 or (total and n / total >= 0.1)):
            conseils.append("créer une spécialité")
        if n >= 3 and sans / n >= 0.3:
            conseils.append("enrichir (sources, consignes)")
        if n >= 5 and float(d.get("cache_hit_rate") or 0) < 0.3:
            conseils.append("pré-remplir la mémoire")
        if fb >= 3 and utile / fb < 0.6:
            conseils.append("revoir la qualité")
        specs.append({"domaine": str(d.get("label") or d.get("domain")), "specialite": bool(d.get("specialty")),
                      "requetes": n, "sans_reponse": sans, "taux_memoire": d.get("cache_hit_rate"),
                      "retours": fb, "utiles": utile, "conseil": ", ".join(conseils) or "ok"})
    specs.sort(key=lambda s: (s["conseil"] == "ok", -s["requetes"]))

    # Impressions laissées par les agents.
    fbs = [f for f in _liste(donnees.get("feedback"), "feedback") if (_date(f) or _num(f.get("ts")) or 0) >= since]
    verdicts = Counter("utile" if _utile(f) else "pas utile" if _utile(f) is False else "sans avis" for f in fbs)
    problemes = Counter(str(f.get("issue")) for f in fbs if f.get("issue"))
    commentaires = [{"agent": _court(f.get("client") or "?", 40), "utile": _utile(f), "issue": f.get("issue") or "",
                     "commentaire": _court(f.get("comment"), 220), "question": _court(f.get("question"), 80)}
                    for f in fbs if str(f.get("comment") or "").strip()][:10]

    fbst = st.get("feedback") or {}
    agents = st.get("clients") or []
    return {
        "periode_jours": jours,
        "activite": {"requetes": total, "questions_distinctes": st.get("distinct_questions"),
                     "taux_repetition": st.get("repeat_rate"), "taux_memoire": st.get("cache_hit_rate"),
                     "servies_par_la_memoire": outc.get("hit", 0), "recherches": outc.get("miss", 0),
                     "sans_reponse": outc.get("unanswered", 0), "latence_ms": st.get("latency_ms"),
                     "agents_actifs": (st.get("clients_activity") or {}).get("active"),
                     "agents_revenus": (st.get("clients_activity") or {}).get("returning")},
        "canaux": st.get("channels") or {},
        "nature": [{"domaine": d.get("domain"), "requetes": d.get("requests"), "memoire": d.get("hits")}
                   for d in (st.get("domains") or [])][:10],
        # Agents (clients techniques) avec leurs répétitions ; agent = en-tête X-Client ou User-Agent.
        "agents": [{"agent": _court(c.get("client"), 50), "requetes": c.get("requests"),
                    **{x: round(y, 4) if isinstance(y, float) else y
                       for x, y in par_agent.get(str(c.get("client") or "inconnu"), _VIDE).items()}}
                   for c in agents][:12],
        "requetes_en_trop": sum(v["requetes_en_trop"] for v in par_agent.values()),
        "cout_des_repetitions_eur": round(sum(v["cout_eur"] for v in par_agent.values()), 4),
        "argent": {"cout_recherches_eur": st.get("estimated_cost_eur"),
                   "aurait_rapporte_eur": st.get("estimated_revenue_eur"),
                   "marge_eur": st.get("estimated_margin_eur"), "prix_par_requete_eur": st.get("price_per_request_eur"),
                   "economise_par_la_memoire_eur": eco.get("estimated_avoided_cost_eur"),
                   "perdu_sans_reponse_eur": eco.get("unanswered_cost_eur"),
                   "rafraichissements_eur": eco.get("refresh_cost_eur"),
                   "cout_moyen_recherche_eur": eco.get("avg_search_cost_eur")},
        "causes_sans_reponse": st.get("unanswered_reasons") or {},
        "specialites": specs[:12],
        "impressions": {"retours": fbst.get("count", len(fbs)), "taux_utile": fbst.get("useful_rate"),
                        "verdicts": dict(verdicts), "problemes": dict(problemes),
                        "erreurs_de_memoire": fbst.get("reuse_errors"), "commentaires": len(commentaires)},
        "ecran": {   # textes des agents : à l'écran seulement
            "classement": [(_court(q.get("question"), 110), q.get("requests")) for q in st.get("top_repeated_questions") or []][:15],
            "sans_reponse": [(_court(q.get("question"), 110), q.get("requests")) for q in st.get("top_unanswered_questions") or []][:10],
            "repetitions": [(n, _court(ag, 30), _court(q, 80), d or "") for n, ag, q, d in repet[:12]],
            "commentaires": commentaires,
        },
        "erreurs_collecte": donnees.get("erreurs") or [],
    }


def _pct(v: Any) -> str:
    try:
        return f"{round(float(v) * 100)} %"
    except (TypeError, ValueError):
        return "—"


def fenetres_304(b: dict[str, Any], passages: dict[str, Any], sante: list[dict[str, Any]],
                 depot: dict[str, Any]) -> list[dict[str, Any]]:
    act, arg, e = b["activite"], b["argent"], b["ecran"]
    j = b["periode_jours"]
    canaux = " · ".join(f"{k} {v}" for k, v in sorted(b["canaux"].items(), key=lambda x: -x[1])) or "—"
    fen = [
        {"type": "stats", "title": f"304 · activité ({j} j)", "items": [
            {"label": "Requêtes", "value": act["requetes"]},
            {"label": "Questions distinctes", "value": act["questions_distinctes"] or 0},
            {"label": "Servies par la mémoire", "value": act["servies_par_la_memoire"]},
            {"label": "Recherches payées", "value": act["recherches"]},
            {"label": "Sans réponse", "value": act["sans_reponse"]},
            {"label": "Taux mémoire", "value": _pct(act["taux_memoire"])},
            {"label": "Coût des recherches", "value": _eur(arg["cout_recherches_eur"])},
            {"label": "Aurait rapporté", "value": _eur(arg["aurait_rapporte_eur"])},
            {"label": "Économisé (mémoire)", "value": _eur(arg["economise_par_la_memoire_eur"])},
            {"label": "Perdu (sans réponse)", "value": _eur(arg["perdu_sans_reponse_eur"])},
        ]},
        {"type": "table", "title": "304 · canaux, nature et agents", "subtitle": f"canaux : {canaux}",
         "columns": ["Agent", "Requêtes", "Répétées", "En trop", "dont mémoire", "Coût en trop"],
         "rows": [[a["agent"], a["requetes"], a["questions_repetees"], a["requetes_en_trop"], a["servies_par_la_memoire"],
                   _eur(a["cout_eur"])] for a in b["agents"]]
         + [[f"↻ {ag} · {q}", n, "", "", "", d] for n, ag, q, d in e["repetitions"][:6]]
         or [["aucun agent", "", "", "", "", ""]]},
        {"type": "table", "title": "304 · classement des demandes", "subtitle": "à remplir en mémoire en priorité",
         "columns": ["Question", "Fois"],
         "rows": [[q, n] for q, n in e["classement"]] + [[f"✗ {q}", n] for q, n in e["sans_reponse"][:6]]
         or [["aucune question répétée", ""]]},
        {"type": "table", "title": "304 · spécialités", "columns": ["Domaine", "Spé.", "Req.", "Sans rép.", "Mémoire", "Conseil"],
         "rows": [[s["domaine"], "oui" if s["specialite"] else "non", s["requetes"], s["sans_reponse"],
                   _pct(s["taux_memoire"]), s["conseil"]] for s in b["specialites"]] or [["aucune activité", "", "", "", "", ""]]},
    ]
    imp = b["impressions"]
    lignes = [f"{imp['retours']} retour(s) · utile {_pct(imp['taux_utile'])} · erreurs de mémoire {imp['erreurs_de_memoire'] or 0}"]
    if imp["problemes"]:
        lignes.append("Problèmes signalés : " + ", ".join(f"{k} ({v})" for k, v in imp["problemes"].items()))
    for c in e["commentaires"]:
        signe = "👍" if c["utile"] else "👎" if c["utile"] is False else "·"
        lignes.append(f"{signe} {c['agent']} : « {c['commentaire']} »" + (f" [{c['issue']}]" if c["issue"] else ""))
    fen.append({"type": "list", "title": "304 · impressions des agents", "items": lignes})
    if passages.get("erreur"):
        fen.append({"type": "text", "title": "304 · passages", "text": f"Journal d'accès illisible : {passages['erreur']}"})
    else:
        st = " · ".join(f"{k} {v}" for k, v in sorted((passages.get("statuts") or {}).items()))
        fen.append({"type": "table", "title": f"304 · passages ({passages.get('total', 0)} appels, "
                                              f"{passages.get('visiteurs', 0)} visiteurs)",
                    "subtitle": f"statuts : {st or '—'}", "columns": ["Appel le plus fréquent", "Fois"],
                    "rows": [[p, n] for p, n in passages.get("chemins") or []]
                    + [[f"visiteur {ip}", n] for ip, n in (passages.get("ips") or [])[:5]] or [["aucun passage", ""]]})
        fen += fenetres_origines(passages)
    fen.append(_fenetre_tech("304 · état technique", sante, depot, b.get("erreurs_collecte")))
    return fen


CATEGORIES = ("agent IA", "navigateur", "robot", "outil / script", "autre", "vide", "non journalisé")


def fenetres_origines(p: dict[str, Any]) -> list[dict[str, Any]]:
    """D'où viennent les visiteurs de 304 : User-Agents (agents IA, navigateurs, robots, outils), Referers, par jour."""
    total, sans = int(p.get("total") or 0), int(p.get("sans_entetes") or 0)
    if not total:
        return []
    if sans >= total:
        return [{"type": "text", "title": "304 · d'où viennent les visiteurs",
                 "text": "Traefik n'enregistre pas encore le User-Agent ni le Referer : origine inconnue pour l'instant "
                         "(accessLog.fields.headers à activer sur le VPS)."}]
    cats = p.get("categories") or {}
    note = f" · {sans} appel(s) d'avant l'activation, sans en-têtes" if sans else ""
    rows = [[f, c, n] for f, c, n in p.get("agents") or []]
    rows += [[f"← {h}", "referer", n] for h, n in (p.get("referers") or [])[:8]]
    fen = [{"type": "table", "title": "304 · d'où viennent les visiteurs",
            "subtitle": " · ".join(f"{c} {cats[c]}" for c in CATEGORIES if cats.get(c)) + note,
            "columns": ["Agent, navigateur ou site d'origine", "Type", "Appels"], "rows": rows or [["—", "", ""]]}]
    jours = list(p.get("par_jour_categories") or {})
    presentes = [c for c in CATEGORIES if cats.get(c)]
    if len(jours) >= 2 and presentes:
        fen.append({"type": "chart", "kind": "stacked", "title": "304 · visiteurs par jour et par type", "labels": jours,
                    "series": [{"name": c, "values": [int((p["par_jour_categories"][j] or {}).get(c, 0)) for j in jours]}
                               for c in presentes]})
    return fen


def _fenetre_tech(titre: str, sante: list[dict[str, Any]], depot: dict[str, Any],
                  autres: list[str] | None = None) -> dict[str, Any]:
    items = []
    for s in sante:
        items.append(f"{s['nom']} : {s['etat'] or '?'} · {s['erreurs_24h']} erreur(s) en 24 h"
                     + (f", dernière {s['derniere_erreur']} UTC" if s.get("derniere_erreur") else ""))
        items += [f"   ✗ {l}" for l in s["dernieres_erreurs"][:3]]
        items += [f"   🔑 {l}" for l in s["cles_suspectes"][:2]]
    if depot:
        items.append(f"Dépôt local : {depot.get('branche', '—')} · {depot.get('dernier_commit', '—')} · "
                     f"{depot.get('fichiers_modifies', 0)} fichier(s) non commité(s)")
        items.append(f"CI : {depot.get('ci', '—')}")
    items += [f"Collecte : {x}" for x in autres or []]
    return {"type": "list", "title": titre, "items": items or ["rien à signaler"]}


# ── IchiVol ──────────────────────────────────────────────────────────────────────────────────────────────────────────

# Exécuté DANS le conteneur du moteur (comme trading_tools) : les jugements d'Ève, GET sur l'API interne.
_EVE = r'''
import os, json, collections, datetime as dt, urllib.request as u
P = os.environ.get("ENGINE_API_PREFIX", "/api/engine")
try:
    d = json.loads(u.urlopen("http://127.0.0.1:8000" + P + "/eve/decisions?limit=300", timeout=20).read())
except Exception as e:
    print(json.dumps({"erreur": (type(e).__name__ + " " + str(e))[:100]})); raise SystemExit
now = dt.datetime.now(dt.timezone.utc)
def age(r):
    try:
        t = dt.datetime.fromisoformat((r.get("created_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return (now - (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc))).total_seconds() / 3600
rs = sorted(d.get("results") or [], key=lambda r: r.get("created_at") or "", reverse=True)
j = [r for r in rs if (age(r) if age(r) is not None else 1e9) < 24]
C = lambda k: dict(collections.Counter(str(r.get(k) or "—") for r in j))
last = rs[0] if rs else None
print(json.dumps({"autonomie": d.get("autonomy_enabled"), "decisions_24h": len(j), "actions_24h": C("eve_action"),
                  "executions_24h": C("execution_status"),
                  "derniere": None if last is None else {"il_y_a_h": round(age(last), 1) if age(last) is not None else None,
                      "symbole": last.get("symbol"), "action": last.get("eve_action"),
                      "execution": last.get("execution_status")}}))
'''


async def _eve() -> dict[str, Any]:
    code, out = await _ssh("docker exec -i ichivol-engine python -", stdin=_EVE, timeout=60, limit=20_000)
    try:
        return json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"erreur": f"Ève illisible (code {code})"}


def analyse_ichivol(portefeuilles: list[dict[str, Any]], sante: list[dict[str, Any]],
                    maintenant: float | None = None, eve: dict[str, Any] | None = None) -> dict[str, Any]:
    from datetime import datetime, timezone

    now = maintenant or time.time()
    dates = []
    for p in portefeuilles:
        dates += [x.get("depuis") for x in p.get("ouvertes") or []] + [x.get("le") for x in p.get("clotures") or []]
    stamps = []
    for d in dates:
        try:
            t = datetime.fromisoformat(str(d))
            stamps.append((t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp())    # le moteur date en UTC
        except ValueError:
            continue
    dernier = max(stamps) if stamps else None
    moteur = next((s for s in sante if s["nom"].endswith("engine")), None)
    en_marche = bool(moteur and moteur["etat"].startswith("running"))
    return {
        "portefeuilles": [{"code": p.get("code"), "libelle": p.get("label"), **(p.get("compte") or {}),
                           **(p.get("stats") or {}), "ouvertes": len(p.get("ouvertes") or [])} for p in portefeuilles],
        "moteur_en_marche": en_marche,
        "dernier_trade_il_y_a_h": round((now - dernier) / 3600, 1) if dernier else None,
        "trade_ces_24h": bool(dernier and now - dernier < 86400),
        "erreurs_24h": sum(s["erreurs_24h"] for s in sante),
        "derniere_erreur_utc": max((s.get("derniere_erreur") or "" for s in sante), default="") or None,
        "causes": [f"{s['nom']} : {c}" for s in sante for c in s["dernieres_erreurs"][:2]],
        "cles_suspectes": sum(len(s["cles_suspectes"]) for s in sante),
        "eve": eve or {"erreur": "non lue"},
        "argent": "VIRTUEL (portefeuilles de test)",
    }


def fenetres_ichivol(b: dict[str, Any], sante: list[dict[str, Any]], depot: dict[str, Any]) -> list[dict[str, Any]]:
    h = b["dernier_trade_il_y_a_h"]
    trade = ("trade en ce moment" if b["trade_ces_24h"] else
             f"aucun trade depuis {h} h" if h is not None else "aucun trade enregistré")
    rows = [[p.get("libelle") or p.get("code"), _eur(p.get("equity")), _eur(p.get("total_pnl")), _eur(p.get("day_change")),
             p.get("ouvertes"), f"{p.get('taux_reussite')} %" if p.get("taux_reussite") is not None else "—",
             p.get("verdict") or "—"] for p in b["portefeuilles"]]
    return [
        {"type": "table", "title": "IchiVol · portefeuilles VIRTUELS",
         "subtitle": f"moteur {'en marche' if b['moteur_en_marche'] else 'ARRÊTÉ'} · {trade}",
         "columns": ["Portefeuille", "Valeur", "P&L total", "Jour", "Ouvertes", "Réussite", "Verdict"],
         "rows": rows or [["aucun portefeuille actif", "", "", "", "", "", ""]]},
        _fenetre_eve(b["eve"]),
        _fenetre_tech("IchiVol · état technique", sante, depot),
    ]


def _fenetre_eve(e: dict[str, Any]) -> dict[str, Any]:
    if e.get("erreur"):
        return {"type": "kv", "title": "IchiVol · Ève", "items": [{"key": "État", "value": f"illisible : {e['erreur']}"}]}
    fmt = lambda x: ", ".join(f"{k} {v}" for k, v in sorted(x.items(), key=lambda kv: -kv[1])) or "—"
    d = e.get("derniere") or {}
    trade = "OUI (autonomie activée)" if e.get("autonomie") else "NON : autonomie coupée, simulation à blanc"
    return {"type": "kv", "title": "IchiVol · Ève", "items": [
        {"key": "Ève trade", "value": trade},
        {"key": "Décisions en 24 h", "value": str(e.get("decisions_24h", 0))},
        {"key": "Ses réponses", "value": fmt(e.get("actions_24h") or {})},
        {"key": "Exécutions", "value": fmt(e.get("executions_24h") or {})},
        {"key": "Dernière décision", "value": (f"il y a {d.get('il_y_a_h')} h · {d.get('symbole')} · {d.get('action')} · "
                                               f"{d.get('execution')}") if d else "aucune"},
    ]}


# ── Autark ───────────────────────────────────────────────────────────────────────────────────────────────────────────

def fenetres_autark(d: dict[str, Any] | None, erreur: str, depot: dict[str, Any]) -> list[dict[str, Any]]:
    if d is None:
        return [_fenetre_tech("Autark", [], depot, [f"Autark illisible : {erreur}"])]
    fmt = lambda x: ", ".join(f"{k} {v}" for k, v in x.items()) if isinstance(x, dict) else str(x if x is not None else "—")
    items = [{"key": "Agents", "value": fmt(d.get("agents"))},
             {"key": "Missions", "value": fmt(d.get("missions_par_statut"))},
             {"key": "Approbations en attente", "value": str(len(d.get("approbations_en_attente") or []))},
             {"key": "Dépense du jour (simulée)", "value": fmt(d.get("depense_du_jour"))}]
    items += [{"key": f"Mission · {m.get('status')}", "value": _court(m.get("title"), 70)} for m in (d.get("missions") or [])[:5]]
    items += [{"key": "Dépôt local", "value": f"{depot.get('branche', '—')} · {depot.get('dernier_commit', '—')}"},
              {"key": "CI", "value": depot.get("ci", "—")}]
    return [{"type": "kv", "title": "Autark · agents et missions", "items": items}]


# ── L'outil ──────────────────────────────────────────────────────────────────────────────────────────────────────────

async def _garde(coro: Any) -> tuple[Any, str]:
    try:
        return await coro, ""
    except Exception as exc:  # noqa: BLE001 — le message ne contient ni jeton ni donnée
        return None, _court(str(exc) or type(exc).__name__, 160)


@tool(
    "projets_brief",
    "Le BRIEF DÉTAILLÉ DES PROJETS QUI TOURNENT, en fenêtres dans l'interface (« brief sur mes projets », « comment "
    "vont mes projets », « le point sur 304 / IchiVol / Autark »). `projets` = liste parmi 304, ichivol, autark (vide = "
    "les trois) ; `jours` = période de 304 (1-90, défaut 7). 304 : nombre et nature des requêtes, par quel canal, "
    "quels agents, requêtes répétées par un même agent, coût des recherches et ce qu'elles auraient rapporté, "
    "classement des demandes à remplir en mémoire, spécialités à enrichir ou à créer, impressions des agents, "
    "passages (appels et visiteurs les plus fréquents) et d'où viennent les visiteurs (agents IA, navigateurs, robots, sites d'origine, par jour). IchiVol : portefeuilles VIRTUELS (dis-le), le moteur trade-t-il, "
    "Ève (trade-t-elle, ce qu'elle accepte ou refuse), erreurs et clés suspectes. Autark : agents, missions, approbations (argent simulé). Pour chacun : erreurs du "
    "code en production, dépôt local et CI. Lecture seule, sans mot de passe. Ensuite résume en 3 à 5 phrases les "
    "points clés et ce qui bloque ; ne lis pas les fenêtres. Questions et commentaires des agents sont à l'écran "
    "seulement : tu n'en reçois que les chiffres.",
    {"type": "object", "properties": {
        "projets": {"type": "array", "items": {"type": "string", "enum": sorted(PROJETS)}},
        "jours": {"type": "integer"}},
     "additionalProperties": False},
)
async def projets_brief(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.brain import ameliorations
    from jarvis_core.modules.dev.sessions import autark_tools
    from jarvis_core.modules.dev.finance import trading_tools
    from jarvis_core.modules.corps.interface.display_tools import display

    choix = [p for p in (a.get("projets") or sorted(PROJETS)) if p in PROJETS] or sorted(PROJETS)
    jours = max(1, min(int(a.get("jours") or 7), 90))
    taches: dict[str, Any] = {}
    if "304" in choix:
        taches |= {"304": _garde(ameliorations.collecter(jours)), "304_passages": _garde(_passages(jours)),
                   "304_sante": _garde(_sante("304")), "304_depot": _garde(_depot(PROJETS["304"]["depot"]))}
    if "ichivol" in choix:
        taches |= {"ichivol": _garde(trading_tools._read()), "ichivol_sante": _garde(_sante("ichivol")),
                   "ichivol_eve": _garde(_eve()),
                   "ichivol_depot": _garde(_depot(PROJETS["ichivol"]["depot"]))}
    if "autark" in choix:
        taches |= {"autark": _garde(autark_tools._read()), "autark_depot": _garde(_depot(PROJETS["autark"]["depot"]))}
    res = dict(zip(taches, await asyncio.gather(*taches.values())))

    fenetres: list[dict[str, Any]] = []
    cerveau: dict[str, Any] = {}
    if "304" in choix:
        donnees, err = res["304"]
        sante, depot = res["304_sante"][0] or [], res["304_depot"][0] or {}
        passages = res["304_passages"][0] or {"erreur": res["304_passages"][1]}
        if donnees is None:
            fenetres.append(_fenetre_tech("304 · état technique", sante, depot, [f"API privée illisible : {err}"]))
            cerveau["304"] = {"erreur": err}
        else:
            b = analyse_304(donnees, jours)
            fenetres += fenetres_304(b, passages, sante, depot)
            cerveau["304"] = {k: v for k, v in b.items() if k != "ecran"} | {
                "passages": {k: passages.get(k) for k in ("total", "visiteurs", "statuts", "par_jour", "categories",
                                                          "agents", "referers", "sans_entetes", "erreur")},
                "erreurs_prod_24h": sum(s["erreurs_24h"] for s in sante), "depot": depot}
    if "ichivol" in choix:
        data, err = res["ichivol"]
        sante, depot = res["ichivol_sante"][0] or [], res["ichivol_depot"][0] or {}
        b = analyse_ichivol(data or [], sante, eve=res["ichivol_eve"][0] or {"erreur": res["ichivol_eve"][1]})
        if data is None:
            b["erreur"] = f"IchiVol illisible : {err}"
        fenetres += fenetres_ichivol(b, sante, depot)
        garder = ("code", "equity", "total_pnl", "day_change", "ouvertes", "trades_clotures", "taux_reussite")
        cerveau["ichivol"] = b | {"portefeuilles": [{k: x.get(k) for k in garder} for x in b["portefeuilles"]],
                                  "depot": depot}
    if "autark" in choix:
        data, err = res["autark"]
        depot = res["autark_depot"][0] or {}
        fenetres += fenetres_autark(data, err, depot)
        cerveau["autark"] = ({k: data.get(k) for k in ("agents", "missions_par_statut", "approbations",
                                                         "depense_du_jour", "monnaie")} if data else {"erreur": err}) \
            | {"depot": depot}

    for i in range(0, len(fenetres), 6):          # display : 6 fenêtres au plus par appel
        await display.handler({"title": "Brief des projets", "subtitle": f"304 sur {jours} jours",
                               "mode": "replace" if i == 0 else "add", "panels": fenetres[i:i + 6]})
    return _text(json.dumps(cerveau, ensure_ascii=False, default=str)[:9000])


PROJETS_TOOLS = [vps_lire, projets_brief]

__all__ = ["PROJETS_TOOLS", "analyse_304", "analyse_ichivol", "commande_lecture", "lire_sante"]
