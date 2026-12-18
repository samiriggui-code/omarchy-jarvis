"""Besoins, santé et découverte de chaque module (étapes 2 à 4 de la refonte par modules, 3/11).

Le manifeste d'un module (`modules/<destination>/<module>/module.toml`) dit :

    [besoins]                          # sans eux, le module ne peut pas marcher : « non configuré »
    secrets = ["JARVIS_HASS_TOKEN"]    # noms de secrets.NOMS (présent dans le trousseau ou l'environnement)
    reglages = ["maison.home_assistant_url"]   # réglages de config qui ne doivent pas être vides
    commandes = ["adb"]                # logiciels de la machine
    modules = ["memoire"]              # autres modules, allumés
    [besoins.option]                   # ils l'améliorent seulement : signalés, jamais bloquants
    secrets = []
    [sante]
    sondes = ["secret:JARVIS_HASS_TOKEN"]
    [decouverte]
    sources = ["mdns:_home-assistant._tcp:maison.home_assistant_url"]

Une sonde dont le réglage est vide ou le secret absent est « non configurée » : elle n'est pas comptée comme une panne
(c'est un besoin facultatif que le propriétaire n'a pas rempli ; un besoin requis manquant, lui, rend le module « non
configuré » avant toute sonde).

Les sondes et les découvertes sont une LISTE FERMÉE interprétée ici : un manifeste ne lance jamais de commande libre.

  secret:NOM               le secret est accepté par son service (secrets.tester : une requête GET de lecture)
  http:<réglage>[/chemin]  l'adresse du réglage répond (toute réponse HTTP, même 401 : le service est là)
  local:<port>[/chemin]    un service de la machine répond sur 127.0.0.1
  tcp:<réglage>[:port]     l'hôte du réglage accepte une connexion (sans rien envoyer) ; le port peut être un réglage
  unite:<nom>              l'unité systemd utilisateur est active
  socket:<chemin>          le fichier ou la prise existe (~ et $XDG_RUNTIME_DIR compris)
  chemin:<réglage>         le dossier du réglage existe

  mdns:<type>:<réglage>    un service annoncé sur le réseau local (avahi-browse) → valeur PROPOSÉE pour le réglage
  adb                      les téléphones Android branchés ou appairés (adb devices)

La découverte PROPOSE ; elle n'écrit rien (c'est le propriétaire qui enregistre, dans Paramètres ou le guide du premier
démarrage). En mode tournage, les adresses proposées sont masquées.

États d'un module : « coupé » (interrupteur), « non configuré » (un besoin manque), « ok », « dégradé » (une sonde sur
plusieurs échoue), « en panne » (toutes échouent), « prêt » (besoins réunis, rien à sonder), « à tester » (pas encore
testé depuis le démarrage).
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SONDES = ("secret", "http", "local", "tcp", "unite", "socket", "chemin")
DECOUVERTES = ("mdns", "adb")
DELAI_S = 6.0
OK, PANNE = "ok", "en panne"
ETATS = ("coupé", "non configuré", "ok", "dégradé", "en panne", "prêt", "à tester")
_DERNIERS: dict[str, dict[str, Any]] = {}
_UNITE = re.compile(r"^[a-zA-Z0-9@._-]{1,80}$")
_MDNS = re.compile(r"^_[a-z0-9-]{1,40}\._(tcp|udp)$")


# ── Validation (appelée par modules.verifier) ────────────────────────────────────────────────────────────────────────
def _reglage_inconnu(id_: str) -> bool:
    from jarvis_core.socle.config import config

    return config.reglage(id_) is None


def valider_sonde(s: str) -> str:
    """« » si la sonde est bien écrite ; sinon ce qui ne va pas."""
    genre, _, arg = s.partition(":")
    if genre not in SONDES or not arg:
        return f"sonde inconnue « {s} » ({', '.join(SONDES)})"
    if genre == "secret":
        from jarvis_core.socle.config import secrets

        return "" if arg in secrets.NOMS else f"sonde : secret inconnu « {arg} »"
    if genre in ("http", "chemin", "tcp"):
        id_ = arg.split("/", 1)[0] if genre == "http" else arg.partition(":")[0] if genre == "tcp" else arg
        if genre == "tcp" and (port := arg.partition(":")[2]) and not port.isdigit() and _reglage_inconnu(port):
            return f"sonde : réglage de port inconnu « {port} »"
        return f"sonde : réglage inconnu « {id_} »" if _reglage_inconnu(id_) else ""
    if genre == "local":
        return "" if re.match(r"^\d{2,5}(/[^\s]*)?$", arg) else f"sonde local mal écrite « {s} »"
    if genre == "unite":
        return "" if _UNITE.match(arg) else f"sonde : unité invalide « {arg} »"
    return ""


def valider_decouverte(s: str) -> str:
    if s == "adb":
        return ""
    genre, _, reste = s.partition(":")
    typ, _, id_ = reste.partition(":")
    if genre != "mdns" or not _MDNS.match(typ) or not id_:
        return f"découverte inconnue « {s} » (mdns:<_type._tcp>:<réglage>, adb)"
    return f"découverte : réglage inconnu « {id_} »" if _reglage_inconnu(id_) else ""


# ── Besoins ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _vide(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == ()


def besoins(m: Any) -> dict[str, Any]:
    """Chaque besoin du module et s'il est réuni. Rien ne sort sur le réseau ; jamais une valeur de secret."""
    from jarvis_core.socle.config import config
    from jarvis_core.socle.config import secrets
    from jarvis_core.socle.registre import modules as M

    b = m.besoins

    def reglage(id_: str) -> bool:
        try:
            v = config.get(id_)
        except KeyError:
            return False
        r = config.reglage(id_)
        return v is True if r is not None and r.type == config.BOOL else not _vide(v)

    def un(genre: str, nom: str, requis: bool) -> dict[str, Any]:
        if genre == "secret":
            s = secrets.NOMS.get(nom)
            ok, lib = secrets.etat(nom) != secrets.ABSENTE, s.libelle if s else nom
        elif genre == "reglage":
            r = config.reglage(nom)
            ok, lib = reglage(nom), r.libelle if r else nom
        elif genre == "commande":
            ok, lib = shutil.which(nom) is not None, nom
        else:
            mod = M.module(nom)
            ok, lib = M.actif(nom), mod.nom if mod else nom
        return {"genre": genre, "nom": nom, "libelle": lib, "ok": ok, "requis": requis}

    out = [un("secret", x, True) for x in b.secrets] + [un("reglage", x, True) for x in b.reglages] + \
        [un("commande", x, True) for x in b.commandes] + [un("module", x, True) for x in b.modules] + \
        [un("secret", x, False) for x in b.option_secrets] + [un("reglage", x, False) for x in b.option_reglages] + \
        [un("commande", x, False) for x in b.option_commandes]
    return {"liste": out, "manquants": [x["libelle"] for x in out if x["requis"] and not x["ok"]],
            "options_manquantes": [x["libelle"] for x in out if not x["requis"] and not x["ok"]]}


# ── Sondes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _http(url: str) -> tuple[bool, str]:
    if not re.match(r"^https?://", url):
        return False, "adresse invalide"
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "jarvis-sante"})
    try:
        with urllib.request.urlopen(req, timeout=DELAI_S) as r:  # noqa: S310 — http(s) seulement, vérifié ci-dessus
            return True, f"HTTP {r.status}"
    except urllib.error.HTTPError as exc:
        return exc.code < 500, f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, str(getattr(exc, "reason", exc))[:80]


def _valeur(id_: str) -> str:
    from jarvis_core.socle.config import config

    v = config.get(id_)
    return "" if _vide(v) else str(v[0] if isinstance(v, (list, tuple)) else v).strip()


def _sonder(s: str) -> dict[str, Any]:
    """Une sonde, bloquante (lancée dans un fil). → {sonde, ok, detail, ms}."""
    t0 = time.monotonic()
    genre, _, arg = s.partition(":")
    ok: bool | None = False
    detail = ""
    try:
        if genre == "secret":
            from jarvis_core.socle.config import secrets

            if secrets.etat(arg) == secrets.ABSENTE:
                return {"sonde": s, "ok": None, "detail": "non configuré", "ms": 0}
            v = secrets.tester(arg)
            ok, detail = v == secrets.OK, v
            if v == secrets.NON_TESTABLE:
                ok, detail = secrets.etat(arg) != secrets.ABSENTE, "présente (non testable)"
        elif genre == "http":
            id_, _, chemin = arg.partition("/")
            base = _valeur(id_)
            if not base:
                return {"sonde": s, "ok": None, "detail": "non configuré", "ms": 0}
            ok, detail = _http(base.rstrip("/") + ("/" + chemin if chemin else ""))
        elif genre == "local":
            port, _, chemin = arg.partition("/")
            ok, detail = _http(f"http://127.0.0.1:{port}/{chemin}")
        elif genre == "tcp":
            id_, _, port = arg.partition(":")
            brut = _valeur(id_)
            if port and not port.isdigit():
                port = _valeur(port)
            u = urlparse(brut if "://" in brut else f"//{brut}")
            hote, p = u.hostname or "", int(port or u.port or 22)
            if not hote:
                return {"sonde": s, "ok": None, "detail": "non configuré", "ms": 0}
            else:
                with socket.create_connection((hote, p), timeout=DELAI_S):
                    ok, detail = True, f"port {p} ouvert"
        elif genre == "unite":
            import subprocess

            r = subprocess.run(["systemctl", "--user", "is-active", arg], capture_output=True, text=True, timeout=DELAI_S)
            ok, detail = r.stdout.strip() == "active", r.stdout.strip() or "inconnue"
        elif genre == "socket":
            p = Path(os.path.expandvars(os.path.expanduser(arg.replace("$XDG_RUNTIME_DIR", os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")))))
            ok, detail = p.exists(), "présent" if p.exists() else "absent"
        elif genre == "chemin":
            v = _valeur(arg)
            if not v:
                return {"sonde": s, "ok": None, "detail": "non configuré", "ms": 0}
            p = Path(os.path.expanduser(v))
            ok, detail = p.exists(), "présent" if p.exists() else "absent"
    except (OSError, ValueError, KeyError) as exc:
        ok, detail = False, str(exc)[:80]
    except Exception as exc:  # noqa: BLE001 — une sonde ne fait jamais tomber les autres
        ok, detail = False, type(exc).__name__
    return {"sonde": s, "ok": ok, "detail": detail, "ms": round((time.monotonic() - t0) * 1000)}


def _etat(coupe: bool, bes: dict[str, Any], sondes: list[dict[str, Any]] | None, a_sonder: bool) -> str:
    if coupe:
        return "coupé"
    if bes["manquants"]:
        return "non configuré"
    if not a_sonder:
        return "prêt"
    if sondes is None:
        return "à tester"
    comptees = [s for s in sondes if s["ok"] is not None]
    if not comptees:
        return "prêt"
    n = sum(1 for s in comptees if s["ok"])
    return OK if n == len(comptees) else PANNE if n == 0 else "dégradé"


async def tester(module_id: str) -> dict[str, Any]:
    """Les besoins puis les sondes du module (en parallèle, chacune bornée). Le résultat est gardé pour Paramètres."""
    from jarvis_core.socle.registre import modules as M

    m = M.module(module_id)
    if m is None:
        raise KeyError(module_id)
    bes = besoins(m)
    coupe = not M.actif(module_id)
    sondes: list[dict[str, Any]] = []
    if not coupe and not bes["manquants"] and m.sondes:
        sondes = list(await asyncio.gather(*(asyncio.wait_for(asyncio.to_thread(_sonder, s), DELAI_S + 4)
                                             for s in m.sondes), return_exceptions=True))
        sondes = [s if isinstance(s, dict) else {"sonde": m.sondes[i], "ok": False, "detail": "délai dépassé", "ms": None}
                  for i, s in enumerate(sondes)]
    res = {"module": module_id, "etat": _etat(coupe, bes, sondes, bool(m.sondes)), "besoins": bes, "sondes": sondes,
           "quand": time.time()}
    _DERNIERS[module_id] = res
    return res


async def tester_tout() -> list[dict[str, Any]]:
    from jarvis_core.socle.registre import modules as M

    return list(await asyncio.gather(*(tester(m.module) for m in M.modules())))


def oublier(*, secret: str = "", reglage: str = "") -> list[str]:
    """Une clé ou un réglage vient de changer : les modules qui s'en servent repassent « à tester »."""
    from jarvis_core.socle.registre import modules as M

    out = []
    for m in M.modules():
        b = m.besoins
        cite = (secret and (secret in b.secrets + b.option_secrets or f"secret:{secret}" in m.sondes)) or \
               (reglage and (reglage in b.reglages + b.option_reglages or any(reglage in x for x in m.sondes)))
        if cite and _DERNIERS.pop(m.module, None) is not None:
            out.append(m.module)
    return out


def etat(module_id: str) -> dict[str, Any]:
    """Sans rien sonder : les besoins (lus sur place) et le dernier test s'il y en a un."""
    from jarvis_core.socle.registre import modules as M

    m = M.module(module_id)
    if m is None:
        raise KeyError(module_id)
    bes = besoins(m)
    dernier = _DERNIERS.get(module_id)
    coupe = not M.actif(module_id)
    if dernier and not coupe and not bes["manquants"]:
        return {**dernier, "besoins": bes}
    return {"module": module_id, "etat": _etat(coupe, bes, None, bool(m.sondes)), "besoins": bes, "sondes": [], "quand": None}


# ── Découverte ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _avahi(typ: str) -> list[dict[str, Any]]:
    import subprocess

    if not shutil.which("avahi-browse"):
        return []
    try:
        r = subprocess.run(["avahi-browse", "-rtp", typ], capture_output=True, text=True, timeout=DELAI_S)
    except (OSError, subprocess.TimeoutExpired):
        return []
    vus, out = set(), []
    for ligne in r.stdout.splitlines():
        c = ligne.split(";")
        if len(c) < 9 or c[0] != "=" or c[2] != "IPv4":
            continue
        cle = (c[7], c[8])
        if cle not in vus:
            vus.add(cle)
            out.append({"nom": c[3].replace("\\032", " "), "hote": c[6], "adresse": c[7], "port": int(c[8] or 0)})
    return out


def _adb() -> list[dict[str, Any]]:
    import subprocess

    adb = os.environ.get("JARVIS_ADB", "adb")
    if not shutil.which(adb):
        return []
    try:
        r = subprocess.run([adb, "devices", "-l"], capture_output=True, text=True, timeout=DELAI_S)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for ligne in r.stdout.splitlines()[1:]:
        c = ligne.split()
        if len(c) >= 2:
            modele = next((x.split(":", 1)[1] for x in c[2:] if x.startswith("model:")), "")
            out.append({"serie": c[0], "etat": c[1], "modele": modele.replace("_", " ")})
    return out


def _masquer() -> bool:
    try:
        from jarvis_core.socle.securite.privacy import confidential

        return confidential()
    except Exception:  # noqa: BLE001
        return False


async def decouvrir(module_id: str) -> dict[str, Any]:
    """Ce que le réseau local annonce pour ce module → valeurs PROPOSÉES pour ses réglages. N'écrit rien."""
    from jarvis_core.socle.config import config
    from jarvis_core.socle.registre import modules as M

    m = M.module(module_id)
    if m is None:
        raise KeyError(module_id)
    masque = _masquer()
    propositions: list[dict[str, Any]] = []
    for src in m.decouverte:
        if src == "adb":
            for t in await asyncio.to_thread(_adb):
                propositions.append({"source": "adb", "reglage": "", "valeur": "•••" if masque else t["serie"],
                                     "libelle": f"téléphone {t['modele'] or ''} ({t['etat']})".replace("  ", " ")})
            continue
        _, typ, id_ = src.split(":", 2)
        r = config.reglage(id_)
        for s in await asyncio.to_thread(_avahi, typ):
            v = f"http://{s['adresse']}:{s['port']}" if id_.endswith("_url") else s["adresse"]
            propositions.append({"source": f"mdns {typ}", "reglage": id_, "libelle": f"{s['nom']} → {r.libelle if r else id_}",
                                 "valeur": "•••" if masque else v, "actuelle": (not masque) and _valeur(id_) == v})
    return {"module": module_id, "propositions": propositions, "sources": list(m.decouverte)}
