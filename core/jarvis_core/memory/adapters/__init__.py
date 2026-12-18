"""Adapters Memory — LocalJson. PgAdapter archivé le 17/11 (core/archives/ancien-monde/). MemPalace = spike M3."""
from __future__ import annotations

from .base import MemoryBackend
from .local_json import LocalJsonAdapter

__all__ = ["MemoryBackend", "LocalJsonAdapter"]
