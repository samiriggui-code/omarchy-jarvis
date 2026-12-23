"""La relève : lit les sources, trie, range. Les tests passent leurs propres lecteurs, sans réseau.

La première lecture du réseau note les appareils déjà là et n'alerte pas. Les fuites d'identifiants ne partent
que si le réglage est ouvert et qu'une clé est au trousseau.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from . import parseurs, stockage, tri

logger = logging.getLogger("jarvis.veille")
AUTO = object()
_KEV = Path.home() / ".local/state/jarvis/veille-kev.json"
_KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
Lecteur = Callable[[], list[dict[str, Any]]]


def _actif() -> bool:
    from jarvis_core.socle.registre import modules

    return modules.actif("veille")


def reglages() -> dict[str, Any]:
    """Lit la section veille. Les noms posés par appliquer() : JARVIS_VEILLE_ACTIF, JARVIS_VEILLE_DOMAINES,
    JARVIS_VEILLE_ADRESSES, JARVIS_VEILLE_BLANCHE, JARVIS_VEILLE_PLAFOND, JARVIS_VEILLE_FENETRE_H,
    JARVIS_VEILLE_FUITES, JARVIS_VEILLE_RELEVE_MIN."""
    from jarvis_core.socle.config.config import get

    domaines = [str(d) for d in (get("veille.domaines") or []) if str(d).strip()]
    if not domaines and (hote := str(get("serveurs.s304_hote") or "").strip()):
        domaines = [hote]
    return {"actif": bool(get("veille.actif")), "domaines": domaines, "adresses": list(get("veille.adresses") or []),
            "blanche": {str(c) for c in (get("veille.liste_blanche") or [])},
            "plafond": int(get("veille.plafond_jour") or 0), "fenetre_s": int(get("veille.fenetre_h") or 6) * 3600,
            "fuites": bool(get("veille.fuites")), "releve_s": max(300, int(get("veille.releve_min") or 15) * 60)}


def relever(lecteurs: dict[str, Lecteur] | None = None, *, trancher: Any = AUTO, **opts: Any) -> dict[str, Any]:
    """Une passe. `lecteurs` remplace les sources réelles. `trancher` None : pas d'appel au modèle."""
    cfg = reglages()
    cfg.update(opts)
    if not cfg["actif"]:
        return stockage.etat()
    brut: list[dict[str, Any]] = []
    for nom, lire in (lecteurs if lecteurs is not None else lecteurs_reels(cfg)).items():
        try:
            brut.extend(lire() or [])
        except Exception as exc:  # noqa: BLE001 — une source muette ne bloque pas les autres
            logger.info("veille : source %s impossible (%s)", nom, type(exc).__name__)
            stockage.noter(nom, "source indisponible")
    juge = _trancher if trancher is AUTO else trancher
    menaces, _, journal = tri.trier(brut, blanche=set(cfg["blanche"]), fenetre_s=int(cfg["fenetre_s"]), trancher=juge)
    for qui, quoi in journal:
        stockage.noter(qui, quoi)
    stockage.integrer(brut, menaces)
    return stockage.etat()


def _trancher(groupes: list[list[dict[str, Any]]]) -> str:
    cle = "appels-" + time.strftime("%Y%m%d")
    n = int(stockage.repere(cle) or "0")
    if n >= reglages()["plafond"]:
        raise RuntimeError("plafond du jour atteint")
    stockage.repere(cle, str(n + 1))
    resume = [{"type": g[0].get("type"), "cible": g[0].get("cible"), "n": len(g),
               "empreintes": [s.get("empreinte") for s in g],
               "texte": str(g[0].get("brut_resume") or "")[:160]} for g in groupes]
    from jarvis_core.socle.moteur.releve import completer

    return completer(json.dumps(resume, ensure_ascii=False)[:6000], system=tri.CONSIGNE, delai=30)


def lecteurs_reels(cfg: dict[str, Any]) -> dict[str, Lecteur]:
    lecteurs: dict[str, Lecteur] = {"reseau": lire_reseau, "journaux": lire_journaux, "failles": lire_failles, "zeek": lire_zeek}
    if cfg["domaines"]:
        lecteurs["certificats"] = lambda: lire_certificats(cfg["domaines"])
    if cfg["fuites"]:
        lecteurs["fuites"] = lambda: lire_fuites(cfg["adresses"])
    return lecteurs


def lire_reseau() -> list[dict[str, Any]]:
    from jarvis_core.modules.maison.reseau import decouverte

    vus = [{"mac": str(m).upper(), "nom": str(h.get("nom") or "appareil")}
           for h in decouverte.machines() for m in (h.get("macs") or [h.get("mac")] or [])]
    macs = {v["mac"] for v in vus if v["mac"]}
    connus = set(json.loads(stockage.repere("macs") or "[]"))
    if not connus:
        stockage.repere("macs", json.dumps(sorted(macs)))
        stockage.noter("Réseau", "inventaire de départ, sans alerte")
        return []
    nouveaux = parseurs.inconnus(vus, connus)
    stockage.repere("macs", json.dumps(sorted(connus | macs)))
    if nouveaux:
        stockage.noter("Réseau", f"{len(nouveaux)} appareil(s) jamais vu(s)")
    return nouveaux


def lire_journaux() -> list[dict[str, Any]]:
    import subprocess

    try:
        r = subprocess.run(["journalctl", "-u", "sshd", "-u", "ssh", "--since", "-24h", "-o", "cat", "--no-pager", "-n", "400"],
                           capture_output=True, text=True, timeout=5)
        lignes = (r.stdout or "").splitlines()
    except (OSError, subprocess.TimeoutExpired):
        lignes = []
    sig = parseurs.journaux(lignes)
    if lignes:
        stockage.noter("Système", "journaux relus")
    return sig


def lire_certificats(domaines: list[str]) -> list[dict[str, Any]]:
    noms: list[str] = []
    for domaine in domaines[:4]:
        for candidat in [domaine, *parseurs.confusables(domaine)[:3]]:
            noms.extend(_json(_crt_url(candidat)))
    sig = parseurs.certificats(noms, domaines)
    stockage.noter("Domaines", f"{len(sig)} nom(s) proche(s)" if sig else "certificats relus")
    return sig


def lire_failles() -> list[dict[str, Any]]:
    sig = parseurs.failles(_catalogue(), _dependances(Path.home() / "Projects"))
    stockage.noter("Failles", f"{len(sig)} dépendance(s) au catalogue" if sig else "catalogue relu")
    return sig


def lire_zeek() -> list[dict[str, Any]]:
    lignes: list[str] = []
    for chemin in (Path("/opt/zeek/logs/current/notice.log"), Path("/usr/local/zeek/logs/current/notice.log")):
        try:
            lignes.extend(chemin.read_text(errors="replace").splitlines()[-200:])
        except OSError:
            continue
    return parseurs.zeek(lignes)


def lire_fuites(adresses: list[str]) -> list[dict[str, Any]]:
    from jarvis_core.socle.config.secrets import secret

    cle = secret("HIBP_API_KEY") or ""
    if not cle:
        stockage.noter("Fuites", "pas de clé, rien n'est envoyé")
        return []
    trouvailles = [t for adr in adresses[:5] for t in _hibp(adr, cle)]
    if trouvailles:
        stockage.noter("Fuites", f"{len(trouvailles)} adresse(s) retrouvée(s)")
    return parseurs.fuites(trouvailles)


def _crt_url(nom: str) -> str:
    return "https://crt.sh/?q=" + urllib.parse.quote(nom) + "&output=json"


def _json(url: str) -> list[str]:
    """Noms de certificats renvoyés par crt.sh. [] si le service ne répond pas."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "jarvis-veille"})
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310 — crt.sh seulement, nom déjà décidé
            data = json.loads(r.read().decode())
    except (OSError, ValueError):
        return []
    noms = []
    for item in data if isinstance(data, list) else []:
        if isinstance(item, dict):
            noms.extend(l.strip() for l in str(item.get("name_value") or "").splitlines() if l.strip())
    return noms[:20]


def _catalogue() -> list[dict[str, str]]:
    if not _KEV.exists() or time.time() - _KEV.stat().st_mtime > 86400:
        try:
            req = urllib.request.Request(_KEV_URL, headers={"User-Agent": "jarvis-veille"})
            with urllib.request.urlopen(req, timeout=12) as r:  # noqa: S310 — flux public de la CISA
                _KEV.parent.mkdir(parents=True, exist_ok=True)
                _KEV.write_bytes(r.read())
        except (OSError, ValueError):
            logger.info("veille : catalogue KEV indisponible")
    try:
        brut = json.loads(_KEV.read_text())
    except (OSError, ValueError):
        return []
    return [{"product": str(v.get("product") or ""), "cve": str(v.get("cveID") or ""), "name": str(v.get("vulnerabilityName") or "")}
            for v in brut.get("vulnerabilities") or []]


def _dependances(racine: Path) -> set[str]:
    noms: set[str] = set()
    if not racine.is_dir():
        return noms
    for chemin in (*racine.glob("*/package.json"), *racine.glob("*/*/package.json")):
        try:
            doc = json.loads(chemin.read_text())
        except (OSError, ValueError):
            continue
        for cle in ("dependencies", "devDependencies"):
            noms.update(str(n) for n in (doc.get(cle) or {}))
    for chemin in (*racine.glob("*/requirements*.txt"), *racine.glob("*/*/requirements*.txt")):
        try:
            lignes = chemin.read_text(errors="replace").splitlines()
        except OSError:
            continue
        noms.update(l.split("==")[0].split(">=")[0].split("[")[0].strip() for l in lignes if l.strip() and not l.startswith("#"))
    return {n for n in noms if n}


def _hibp(adresse: str, cle: str) -> list[dict[str, str]]:
    url = "https://haveibeenpwned.com/api/v3/breachedaccount/" + urllib.parse.quote(adresse) + "?truncateResponse=false"
    req = urllib.request.Request(url, headers={"User-Agent": "jarvis-veille", "hibp-api-key": cle})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:  # noqa: S310 — seulement si le réglage fuites est ouvert
            data = json.loads(r.read().decode())
    except Exception as exc:  # noqa: BLE001 — 404 = aucune fuite ; le reste : on réessaie plus tard
        logger.info("veille : fuites indisponibles (%s)", type(exc).__name__)
        return []
    return [{"adresse": adresse, "nom": str(b.get("Name") or ""), "date": str(b.get("BreachDate") or "")}
            for b in data if isinstance(b, dict)]


async def demarrer() -> None:
    """Tâche permanente du Core."""
    await asyncio.sleep(90)
    while True:
        if _actif():
            try:
                await asyncio.to_thread(relever)
            except Exception as exc:  # noqa: BLE001 — une relève ratée se reprend à la suivante
                logger.info("veille : relève impossible (%s)", type(exc).__name__)
        try:
            pause = reglages()["releve_s"]
        except Exception:  # noqa: BLE001 — réglage illisible : un quart d'heure
            pause = 900
        await asyncio.sleep(pause)
