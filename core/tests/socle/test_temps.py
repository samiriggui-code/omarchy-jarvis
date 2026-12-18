"""L'horloge UTC de `socle/util/temps.py`."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.util import temps


def test_maintenant_utc() -> None:
    t = temps.maintenant_utc()
    assert t.tzinfo is UTC
    assert abs(datetime.now(UTC) - t) < timedelta(seconds=5)


def test_horodatage_utc() -> None:
    h = temps.horodatage_utc()
    assert h.endswith("+00:00")
    assert abs(datetime.now(UTC) - datetime.fromisoformat(h)) < timedelta(seconds=5)
