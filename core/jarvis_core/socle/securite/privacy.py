"""Confidentialité de ce que Jarvis dit et montre.

Toujours, à la voix comme à l'écran : clés, jetons et mots de passe sont masqués.
En MODE TOURNAGE (vidéos à publier : « mode tournage » … « fin du mode tournage ») et pendant
un brief qui se déroule : en plus, aucun prénom de la famille (seul celui du propriétaire),
ni adresse IP (hors 127.x) ni adresse MAC. Hors tournage, la maison reprend ses prénoms.
Les prénoms viennent de foyer.json et people.json, jamais du dépôt.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from jarvis_core.socle.util.texte import plier as _fold

_IPV4 = re.compile(r"\b(?!127\.)(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3}(?::\d{2,5})?\b")
_IPV6 = re.compile(r"\b(?:[0-9a-f]{1,4}:){3,7}[0-9a-f]{1,4}\b", re.I)
_MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.I)
_SECRET = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|ghp_[A-Za-z0-9]{20,}|gh[ousr]_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|"
    r"AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}|"
    r"[A-Fa-f0-9]{32,}|[A-Za-z0-9+/]{40,}={0,2})\b")
_PASSWORD = re.compile(r"(?i)\b(mot de passe|password|passwd|token|jeton|api[_ -]?key|secret)\b(\s*[:=]\s*)\S+")


def family_names() -> list[str]:
    """Prénoms des proches (pas celui du propriétaire), depuis la configuration privée."""
    names: set[str] = set()
    cfg = Path.home() / ".config/jarvis"
    try:
        for p in json.loads((cfg / "people.json").read_text(encoding="utf-8")).values():
            if p.get("name"):
                names.add(str(p["name"]))
    except (OSError, ValueError):
        pass
    try:
        foyer = json.loads((cfg / "foyer.json").read_text(encoding="utf-8"))
        owner = _fold(str((foyer.get("proprietaire") or {}).get("prenom") or ""))
        for key in ("enfants", "famille"):
            for m in foyer.get(key) or []:
                n = m.get("prenom") if isinstance(m, dict) else m
                if n:
                    names.add(str(n))
    except (OSError, ValueError):
        owner = ""
    return sorted(n for n in names if _fold(n) != owner and len(n) >= 3)


def _names_re() -> re.Pattern[str] | None:
    names = family_names()
    if not names:
        return None
    variants = {v for n in names for v in (n, _fold(n))}
    return re.compile(r"\b(" + "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True)) + r")\b", re.I)


FILMING = Path.home() / ".local/state/jarvis/tournage.json"


def filming() -> bool:
    """Mode tournage en cours (interrupteur explicite, survit aux redémarrages)."""
    try:
        return bool(json.loads(FILMING.read_text(encoding="utf-8")).get("on"))
    except (OSError, ValueError):
        return False


def set_filming(on: bool) -> None:
    import time

    FILMING.parent.mkdir(parents=True, exist_ok=True)
    FILMING.write_text(json.dumps({"on": on, "t": time.time()}), encoding="utf-8")
    if on:
        from jarvis_core.brain.voix import cue

        cue("privacy_mode")                # « Mode confidentialité activé. »


CAMERA_FLAG = Path.home() / ".config/jarvis/camera-masque.json"


def camera_masked() -> bool:
    """Les images de la caméra (personnes) sont-elles masquées ? NON par défaut ; « masque la caméra » l'active (brief filmé
    avec les enfants dans la pièce), « montre la caméra » le coupe. Même activé, le masquage ne joue qu'en brief / tournage."""
    try:
        on = bool(json.loads(CAMERA_FLAG.read_text(encoding="utf-8")).get("on"))
    except (OSError, ValueError):
        on = False
    return on and confidential()


def set_camera_masked(on: bool) -> None:
    CAMERA_FLAG.parent.mkdir(parents=True, exist_ok=True)
    CAMERA_FLAG.write_text(json.dumps({"on": on}), encoding="utf-8")


def confidential() -> bool:
    """Ce qu'on dit et montre peut être publié : tournage, ou brief en train de se dérouler."""
    return filming() or brief_active()


def brief_active() -> bool:
    try:
        from jarvis_core.modules.corps.soi import presentation

        import time

        t = presentation._tour
        if not t.get("active"):
            return False
        # en pause depuis plus de 15 min : on n'est plus en démonstration, la maison reprend ses prénoms
        return not (t.get("paused") and time.time() - float(t.get("paused_at") or 0) > 900)
    except Exception:  # noqa: BLE001
        return False


def scrub_text(text: str, *, speech: bool = False, hide_family: bool | None = None) -> str:
    """Masque toujours clés et mots de passe ; en tournage, aussi les prénoms de la famille, IP et MAC."""
    if not text:
        return text
    conf = hide_family if hide_family is not None else confidential()
    out = _SECRET.sub("" if speech else "••••••", text)
    out = _PASSWORD.sub(lambda m: m.group(1) + ("" if speech else m.group(2) + "••••••"), out)
    if conf:
        ip = "une adresse masquée" if speech else "•••.•••.•••.•••"
        out = _IPV4.sub(ip, out)
        out = _IPV6.sub(ip, out)
        out = _MAC.sub("" if speech else "••:••:••:••:••:••", out)
    if conf:
        rx = _names_re()
        if rx is not None:
            out = rx.sub("un membre de la famille" if speech else "•••", out)
    return re.sub(r"\s{2,}", " ", out).strip() if speech else out


def scrub_data(obj: Any, *, hide_family: bool | None = None) -> Any:
    """Même chose, en profondeur, pour les données envoyées à l'interface (les adresses http locales restent)."""
    fam = confidential() if hide_family is None else hide_family
    if isinstance(obj, str):
        if obj.startswith(("http://127.0.0.1", "/", "data:")):
            return obj
        return scrub_text(obj, hide_family=fam)
    if isinstance(obj, list):
        return [scrub_data(x, hide_family=fam) for x in obj]
    if isinstance(obj, dict):
        return {k: scrub_data(v, hide_family=fam) for k, v in obj.items()}
    return obj
