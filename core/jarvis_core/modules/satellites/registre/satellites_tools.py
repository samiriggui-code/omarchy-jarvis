"""Outil `satellites` (4/11) : le REGISTRE de tous les satellites de Jarvis et leur diagnostic.

Chaque satellite (le Pi du salon, les tablettes, demain un Pi dans la chambre) s'enregistre auprès du Core avec ses
capacités (micro, enceinte, caméra, écran…) et envoie un battement de cœur : c'est `devices.py`, gardé d'un démarrage
à l'autre dans ~/.config/jarvis/satellites.json. Jarvis de bureau le consulte ici :

  action liste       → chaque satellite connu : type, pièce, en ligne ou non, dernier signe de vie, capacités ;
  action diagnostic  → pour un satellite (ou tous) : ce que dit le registre, s'il est sur le réseau d'après le dernier
                       balayage (sans nouvelle sonde), et l'examen propre à son type (l'application d'une tablette,
                       l'état réel du Pi du salon), puis les problèmes trouvés.

Lecture seule. Jamais d'adresse, de nom d'hôte ni de jeton dans la réponse.
"""
from __future__ import annotations

import asyncio
import json
import socket
import time
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _text
from jarvis_core.socle.util.texte import cle_alnum

ACTIONS = ("liste", "diagnostic")
TYPES = {"raspberry_pi": "Raspberry Pi", "tablet": "tablette", "phone": "téléphone", "nuc": "PC de Jarvis", "pc_client": "PC",
         "browser": "navigateur", "vps": "serveur distant"}


def _plier(t: str) -> str:
    return cle_alnum(str(t))


def _depuis(s: float) -> str:
    s = max(0.0, s)
    return ("à l'instant" if s < 60 else f"il y a {round(s / 60)} min" if s < 3600 else
            f"il y a {round(s / 3600)} h" if s < 86400 else f"il y a {round(s / 86400)} j")


def _fiche(dev: Any, R: Any) -> dict[str, Any]:
    caps = R.capacites(dev)
    return {"satellite": dev.device_id, "nom": str(dev.metadata.get("label") or dev.device_id),
            "type": TYPES.get(dev.type, dev.type), "piece": R.piece(dev), "en_ligne": bool(dev.online),
            "dernier_signe_de_vie": _depuis(time.time() - dev.last_seen) if dev.last_seen else "jamais",
            "capacites": sorted(c for c in caps if not c.startswith("app.software.") and c != "system.inventory"),
            "logiciels_annonces": sum(1 for c in caps if c.startswith("app.software."))}


def _sur_le_reseau(dev: Any, R: Any) -> str:
    """D'après le DERNIER balayage du réseau local (module Réseau), sans en lancer un : présent, absent, ou inconnu."""
    from jarvis_core.modules.maison.reseau import decouverte as D

    hote = R.hote(dev)
    if not hote:
        return "adresse inconnue du Core"
    try:
        ip = socket.gethostbyname(hote) if not hote.replace(".", "").isdigit() else hote
    except OSError:
        return "son nom ne se résout pas sur le réseau local"
    age = time.monotonic() - D._RESEAU.get("quand", -1e9)          # noqa: SLF001 — lecture du cache seulement
    if age > 600:
        return "pas de balayage récent du réseau"
    return "présent sur le réseau" if any(ip in h["ips"] for h in D._RESEAU.get("hotes", [])) else \
        "absent du réseau au dernier balayage"  # noqa: SLF001


async def _examen(dev: Any, R: Any) -> dict[str, Any]:
    """L'examen propre au type ; rien si le type n'en a pas."""
    if dev.type in ("tablet", "phone"):           # un téléphone passe par la même application qu'une tablette
        from jarvis_core.modules.satellites.android import tablette as T

        e = next((x for x in T.etat_tablettes() if x["tablette"] == dev.device_id), None)
        return {"application": e} if e else {}
    if dev.type == "raspberry_pi" and R.piece(dev) == "salon":
        from jarvis_core.modules.satellites.satellite_salon import satellite as S

        try:
            return {"etat_du_pi": S.resume(await asyncio.to_thread(S.lire, journal=0))}
        except Exception as exc:  # noqa: BLE001
            return {"etat_du_pi": f"illisible ({type(exc).__name__})"}
    return {}


def _problemes(f: dict[str, Any], ex: dict[str, Any]) -> list[str]:
    p = []
    if not f["en_ligne"]:
        if f["_age"] < 180:
            p.append("ne s'est pas encore manifesté depuis le redémarrage de Jarvis")
        else:
            p.append(f"ne s'est pas manifesté depuis {f['dernier_signe_de_vie'].replace('il y a ', '')} "
                     "(un satellite en marche envoie un battement toutes les 30 s environ)")
    if f.get("reseau") == "absent du réseau au dernier balayage":
        p.append("absent du réseau : éteint, sans batterie, ou Wi-Fi coupé")
    app = ex.get("application") or {}
    if app and not app.get("connectee"):
        p.append("son application Jarvis n'est pas connectée")
    if app.get("connectee") and app.get("micro") == "aucun son reçu":
        p.append("le micro de la tablette n'arrive pas au Core")
    if app.get("connectee") and not app.get("applications"):
        p.append("la tablette n'a pas envoyé la liste de ses applications (action recharger de l'outil tablette)")
    pi = ex.get("etat_du_pi")
    if isinstance(pi, dict) and pi.get("en_ligne") is False:
        p.append(f"le Pi ne répond pas : {pi.get('raison') or 'injoignable'}")
    elif isinstance(pi, dict):
        for k in ("micro", "enceintes", "camera"):
            if pi.get(k) not in (None, "pret", "ok", "actif", "en_marche", "ecoute", "en_ecoute"):
                p.append(f"{k} : {pi.get(k)}")
    return p


@tool(
    "satellites",
    "Le REGISTRE de tous les satellites de Jarvis (Pi du salon, tablettes, un Pi dans une autre pièce…) : ceux qui se "
    "sont enregistrés auprès de lui, leurs capacités, leur état. action liste (« quels satellites as-tu ? », « qu'est-ce "
    "qui est branché à toi ? ») ; action diagnostic (« diagnostique la tablette », « le Pi de la chambre va bien ? », "
    "« il y a un problème avec un satellite ? ») avec `satellite` (son identifiant, son nom ou sa pièce ; vide : tous) "
    "→ ce que dit le registre, sa présence sur le réseau, l'examen de son type et les problèmes trouvés. Un satellite "
    "absent du registre ne s'est jamais enregistré : dis-le. Jamais d'adresse dans ta réponse.",
    {"type": "object", "properties": {"action": {"type": "string", "enum": list(ACTIONS)}, "satellite": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def satellites(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.satellites.registre import routage as R

    action = a["action"]
    if action not in ACTIONS:
        return _text(f"action inconnue : {action}", error=True)
    reg = R.registre()
    if reg is None:
        return _text("le registre des satellites n'est pas encore monté (le Core démarre)", error=True)
    devs = [d for d in (reg.get_device(x["device_id"]) for x in reg.list_devices()) if d is not None]
    if action == "liste":
        return _text(json.dumps({"satellites": [_fiche(d, R) for d in devs]}, ensure_ascii=False))
    voulu = _plier(str(a.get("satellite") or ""))
    cibles = [d for d in devs if not voulu or voulu in (_plier(d.device_id), _plier(d.metadata.get("label") or ""),
                                                        _plier(R.piece(d)))]
    if not cibles:
        connus = ", ".join(f"{_fiche(d, R)['nom']} ({R.piece(d)})" for d in devs) or "aucun"
        return _text(f"aucun satellite « {a.get('satellite')} » ne s'est jamais enregistré auprès de Jarvis. "
                     f"Connus : {connus}.", error=True)
    sortie = []
    for d in cibles:
        f = _fiche(d, R)
        if d.device_id != R.CORE:
            f["reseau"] = await asyncio.to_thread(_sur_le_reseau, d, R)
        ex = await _examen(d, R)
        f.update(ex)
        f["_age"] = time.time() - d.last_seen
        f["problemes"] = _problemes(f, ex) or ["aucun"]
        f.pop("_age")
        sortie.append(f)
    return _text(json.dumps({"diagnostic": sortie}, ensure_ascii=False))


REGISTRE_TOOLS = [satellites]

__all__ = ["REGISTRE_TOOLS"]
