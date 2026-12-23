"""Ce que le check système garde d'une fois sur l'autre, dans un seul petit fichier de la machine (jamais dans le dépôt) :
les points mis de côté, les appareils reconnus par le propriétaire (empreinte de l'adresse matérielle, jamais l'adresse),
et l'adresse de la centrale d'alarme s'il l'a donnée."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

FICHIER = Path(os.environ.get("JARVIS_CONTROLE_FICHIER", Path.home() / ".local/share/jarvis/controle.json"))


def lire() -> dict[str, Any]:
    try:
        d = json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {"de_cote": [str(x) for x in d.get("de_cote") or []], "reconnus": [str(x) for x in d.get("reconnus") or []],
            "alarme": str(d.get("alarme") or "")}


def ecrire(d: dict[str, Any]) -> None:
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    tmp = FICHIER.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(FICHIER)


def basculer(liste: str, valeur: str) -> bool:
    """Ajoute la valeur à la liste, ou l'en retire. → elle y est maintenant."""
    d = lire()
    valeurs = d[liste]
    present = valeur in valeurs
    d[liste] = [v for v in valeurs if v != valeur] if present else [*valeurs, valeur]
    ecrire(d)
    return not present


def empreinte(mac: str) -> str:
    return hashlib.sha256(mac.upper().encode()).hexdigest()[:12]
