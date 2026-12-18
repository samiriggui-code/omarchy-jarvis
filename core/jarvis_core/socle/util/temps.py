"""L'horloge UTC, écrite une seule fois (avant l'étape 5B : six copies de `_utc_now` dans le Core)."""

from __future__ import annotations

from datetime import UTC, datetime


def maintenant_utc() -> datetime:
    """L'instant présent, daté en UTC (fuseau attaché)."""
    return datetime.now(UTC)


def horodatage_utc() -> str:
    """L'instant présent en UTC, au format ISO 8601 (« 2026-11-17T09:30:00.123456+00:00 »)."""
    return datetime.now(UTC).isoformat()
