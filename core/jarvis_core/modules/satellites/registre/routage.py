"""Le routage des capacités par pièce (14/10, cahier des charges §5.2) : le registre des appareils sert enfin à agir.

Jusqu'ici le registre (`devices.DeviceRegistry`) ne faisait que lister : le Core visait « le Pi du salon » par des
adresses écrites dans `core/.env`. Ici, une demande vise une PIÈCE et une CAPACITÉ (`audio.output`, `camera.capture`,
`audio.input`…) ; le routeur trouve l'appareil en ligne qui l'annonce dans cette pièce, et son adresse.

  - la pièce d'un appareil : `metadata.piece`, sinon `metadata.role` / `label` (« Salon » → « salon ») ; un satellite
    qu'on déplace (le Pi du salon vers la chambre) change de pièce en changeant son étiquette, sans toucher au Core ;
  - l'adresse d'un appareil, dans l'ordre : l'adresse d'où il s'est annoncé (`satellite.noter_annonce`, tenu par
    l'ingest), puis son nom d'hôte annoncé (`<hôte>.local`) ; le port vient de ce que la capacité annonce (« :8768 »)
    ou du port connu du satellite ;
  - le Core lui-même (`nuc-main`) est l'appareil de la pièce « bureau » : sa sortie son est le PC.

Aucune adresse n'est rendue au cerveau ni à l'interface : `vue()` dit qui a quoi, par pièce, en ligne ou non.
Repli : si le registre ne connaît aucun appareil pour la sortie son du satellite, l'ancienne configuration
(`JARVIS_SALON_SPEAKER_URL`) sert encore.
"""
from __future__ import annotations

import re
from typing import Any
from jarvis_core.socle.util.texte import ascii_puis_minuscules

PORTS = {"audio.output": 8767, "speaker.output": 8767, "audio.input": 8767, "camera.capture": 8768, "etat": 8770}
CORE = "nuc-main"


def _cle(t: str) -> str:
    t = ascii_puis_minuscules(str(t or "")).strip()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def registre() -> Any:
    try:
        from jarvis_core.modules.satellites.satellite_salon.salon_ingest import _Handler

        return _Handler.devices
    except Exception:  # noqa: BLE001
        return None


def piece(dev: Any) -> str:
    if getattr(dev, "device_id", "") == CORE:
        return "bureau"
    m = getattr(dev, "metadata", None) or {}
    return _cle(m.get("piece") or m.get("role") or m.get("label") or "") or "inconnue"


def capacites(dev: Any) -> dict[str, Any]:
    """capability_id → métadonnées (seulement les capacités présentes)."""
    return {cid: dict(c.metadata or {}) for cid, c in (getattr(dev, "capabilities", None) or {}).items()
            if c.value is not False}


def appareils(capacite: str = "", piece_: str = "", *, reg: Any = None, en_ligne: bool = True) -> list[Any]:
    reg = reg if reg is not None else registre()
    if reg is None:
        return []
    devs = reg.iter_online() if en_ligne else [reg.get_device(d["device_id"]) for d in reg.list_devices()]
    p = _cle(piece_)
    return [d for d in devs if d is not None and (not capacite or capacite in capacites(d))
            and (not p or piece(d) == p)]


def hote(dev: Any) -> str:
    """Où joindre l'appareil (sans port) : l'adresse de son annonce, sinon son nom d'hôte."""
    try:
        from jarvis_core.modules.satellites.satellite_salon.satellite import _annonces

        if dev.device_id in _annonces:
            return _annonces[dev.device_id][0]
    except Exception:  # noqa: BLE001
        pass
    nom = str((getattr(dev, "metadata", None) or {}).get("host") or "").strip()
    return (nom if "." in nom else f"{nom}.local") if nom else ""


def url(dev: Any, capacite: str) -> str:
    """Base HTTP de la capacité sur l'appareil (http://hôte:port), ou "" si on ne sait pas le joindre."""
    h = hote(dev)
    if not h:
        return ""
    meta = capacites(dev).get(capacite) or {}
    port = PORTS.get(capacite, 0)
    for v in meta.values():
        if isinstance(v, str) and (m := re.match(r"^:(\d{2,5})\b", v)):
            port = int(m.group(1))
            break
    return f"http://{h}:{port}" if port else ""


def sortie_son(piece_: str, *, reg: Any = None) -> str | None:
    """device_id de la sortie son de la pièce (le PC pour le bureau) ; None si la pièce n'en a pas."""
    if _cle(piece_) in ("bureau", "pc", "ici"):
        return CORE
    for d in appareils("audio.output", piece_, reg=reg) + appareils("speaker.output", piece_, reg=reg):
        if d.device_id != CORE:
            return d.device_id
    return None


def vue(*, reg: Any = None) -> dict[str, Any]:
    """Par pièce : les appareils, en ligne ou non, et ce qu'ils savent faire. Sans adresse."""
    reg = reg if reg is not None else registre()
    if reg is None:
        return {"pieces": {}, "raison": "registre des appareils pas encore monté"}
    pieces: dict[str, list[dict[str, Any]]] = {}
    for d in reg.list_devices():
        dev = reg.get_device(d["device_id"])
        if dev is None:
            continue
        pieces.setdefault(piece(dev), []).append({
            "appareil": dev.device_id, "nom": str(dev.metadata.get("label") or dev.device_id), "en_ligne": bool(dev.online),
            "capacites": sorted(capacites(dev))})
    return {"pieces": pieces}


# Branché par desktop_core : (texte, device_id) → dit le texte sur la sortie son de cet appareil.
parler: Any = None


__all__ = ["CORE", "parler", "appareils", "capacites", "hote", "piece", "sortie_son", "url", "vue"]
