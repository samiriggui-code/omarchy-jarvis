"""Capacités runtime d'un artefact : catalogue, contrôle et journal d'audit.

Une capacité est déclarée dans ``meta.json`` (« capabilities »). Le shell la
vérifie avant de relayer un appel, et le bridge la revérifie côté backend :
le shell n'est que du JavaScript, il ne fait pas foi.

Chaque source de données est une capacité à part (``data:ichivol``…) : un
tableau IchiVol n'a pas accès à GitHub.

Journal : ``<racine>/_audit.sqlite``, table ``calls``. On y écrit l'artefact,
la capacité, la méthode, l'horodatage, accepté ou refusé, la durée et un code
d'erreur court — jamais les arguments ni les réponses (pas de données
utilisateur dans les journaux).
"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DATA_SOURCES = ("ichivol", "github", "304notmodified")

# capacité → méthodes autorisées
METHODS: dict[str, frozenset[str]] = {
    "db": frozenset({"get", "set", "update", "delete", "list", "query"}),
    "ask": frozenset({"ask"}),
    "data": frozenset({"query"}),
    "assets": frozenset({"upload", "list", "url"}),
    "viewer": frozenset({"get"}),
}

KNOWN: frozenset[str] = frozenset({"db", "ask", "assets", "viewer"} | {f"data:{s}" for s in DATA_SOURCES})


class CapabilityError(Exception):
    """Appel refusé ; ``code`` est renvoyé tel quel à la page."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def normalize_capabilities(caps: Any) -> list[str]:
    if not isinstance(caps, (list, tuple, set)):
        raise CapabilityError("bad_capabilities", "liste de capacités attendue")
    out = sorted({str(c).strip() for c in caps})
    unknown = [c for c in out if c not in KNOWN]
    if unknown:
        raise CapabilityError("unknown_capability", f"capacités inconnues : {', '.join(unknown)}")
    return out


def required(cap: Any, method: Any, args: Any) -> str:
    """Capacité exigée par un appel, ou CapabilityError si l'appel est mal formé."""
    if not isinstance(cap, str) or cap not in METHODS:
        raise CapabilityError("unknown_capability")
    if not isinstance(method, str) or method not in METHODS[cap]:
        raise CapabilityError("unknown_method")
    if cap == "data":
        source = args.get("source") if isinstance(args, dict) else None
        if source not in DATA_SOURCES:
            raise CapabilityError("unknown_source")
        return f"data:{source}"
    return cap


def check(meta: dict[str, Any], cap: Any, method: Any, args: Any) -> str:
    need = required(cap, method, args)
    if need not in (meta.get("capabilities") or []):
        raise CapabilityError("capability_not_declared", f"capacité « {need} » non déclarée")
    return need


# ── journal ──────────────────────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  id          INTEGER PRIMARY KEY,
  ts          TEXT NOT NULL,
  artifact_id TEXT NOT NULL,
  version     INTEGER,
  capability  TEXT NOT NULL,
  method      TEXT NOT NULL,
  allowed     INTEGER NOT NULL,
  duration_ms INTEGER,
  error       TEXT
);
CREATE INDEX IF NOT EXISTS calls_by_artifact ON calls (artifact_id, ts);
"""


class Audit:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._ready = False

    def _conn(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        if not self._ready:
            conn.executescript(_SCHEMA)
            self._ready = True
        return conn

    def log(self, *, artifact_id: str, version: int | None, capability: str, method: str,
            allowed: bool, duration_ms: int | None = None, error: str | None = None) -> None:
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        with self._lock:
            conn = self._conn()
            try:
                with conn:
                    conn.execute(
                        "INSERT INTO calls (ts, artifact_id, version, capability, method, allowed, duration_ms, error)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (ts, artifact_id[:40], version, str(capability)[:40], str(method)[:40],
                         1 if allowed else 0, duration_ms, (error or None) and str(error)[:60]),
                    )
            finally:
                conn.close()

    def recent(self, artifact_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        conn = self._conn()
        conn.row_factory = sqlite3.Row
        try:
            if artifact_id:
                rows = conn.execute("SELECT * FROM calls WHERE artifact_id = ? ORDER BY id DESC LIMIT ?",
                                    (artifact_id, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
