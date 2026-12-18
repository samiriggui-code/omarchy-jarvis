"""
JARVIS Core — couche DB (PostgreSQL prod / SQLite fallback).

SQLAlchemy 2 + Alembic. HUD/Dashboard n’accèdent jamais à la DB directement.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .config import database_url, default_data_dir, describe_backend

if TYPE_CHECKING:
    from .session import get_engine, get_session_factory, run_migrations, session_scope

# La session charge SQLAlchemy : importée au premier usage (cahier des charges §5.6, étage 4). `default_data_dir`
# (le dossier des profils, lu par la voix au démarrage) n'en a pas besoin.
_DIFFERES = ("get_engine", "get_session_factory", "session_scope", "run_migrations")


def __getattr__(name: str) -> Any:
    if name in _DIFFERES:
        from . import session

        value = getattr(session, name)
        globals()[name] = value
        return value
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "database_url",
    "default_data_dir",
    "describe_backend",
    "get_engine",
    "get_session_factory",
    "session_scope",
    "run_migrations",
]
