"""Une source publique par fichier : lecture (via `reseau`), analyse, filtre. Rien n'y est inventé."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def iso_ms(ms: float | int | None) -> str | None:
    if ms is None:
        return None
    return datetime.fromtimestamp(float(ms) / 1000, timezone.utc).isoformat(timespec="seconds")


def reponse(env: dict[str, Any], elements: list[dict[str, Any]], total: int, **extra: Any) -> dict[str, Any]:
    """L'enveloppe du cache (source, maj, perime, erreur) plus les éléments filtrés ; sans les données brutes."""
    out = {k: v for k, v in env.items() if k != "donnees"}
    out.update(total=total, elements=elements, **extra)
    return out
