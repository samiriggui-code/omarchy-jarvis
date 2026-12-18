"""Le foyer : les données personnelles (prénoms, tablettes, identité du propriétaire).

Elles ne sont JAMAIS dans le dépôt : elles vivent dans ~/.config/jarvis/foyer.json
(voir omarchy/foyer.example.json), sauvegardé avec les autres réglages privés.
Le code n'emploie que des marqueurs, remplis ici au moment de parler au cerveau :
  %OWNER%   prénom du propriétaire (ex. « Alex »)
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

FILE = Path.home() / ".config/jarvis/foyer.json"


@lru_cache(maxsize=1)
def load() -> dict[str, Any]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — sans fichier : un foyer anonyme
        return {}


def owner() -> str:
    return str((load().get("proprietaire") or {}).get("prenom") or "le propriétaire")


def github_owner() -> str:
    return str((load().get("proprietaire") or {}).get("github") or "")


def tablets() -> dict[str, str]:
    return dict(load().get("tablettes") or {})


def fill(text: str) -> str:
    """Remplace les marqueurs du code par les données du foyer."""
    return text.replace("%OWNER%", owner())
