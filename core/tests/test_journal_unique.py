"""Le journal du Core est configuré à un seul endroit (`jarvis_core.configurer_journal`), httpx et httpcore à WARNING."""

from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

import jarvis_core  # noqa: E402


def test_httpx_et_httpcore_a_warning() -> None:
    avant = logging.getLogger().handlers[:], logging.getLogger().level
    try:
        jarvis_core.configurer_journal()
        assert logging.getLogger().level == logging.INFO
        assert logging.getLogger("httpx").level == logging.WARNING
        assert logging.getLogger("httpcore").level == logging.WARNING
    finally:
        logging.getLogger().handlers[:] = avant[0]
        logging.getLogger().setLevel(avant[1])
        logging.getLogger("httpx").setLevel(logging.NOTSET)
        logging.getLogger("httpcore").setLevel(logging.NOTSET)


def test_le_point_d_entree_du_core_configure_une_fois() -> None:
    source = (CORE / "jarvis_core" / "__init__.py").read_text(encoding="utf-8")
    assert len(re.findall(r"logging\.basicConfig\(", source)) == 1
    assert len(re.findall(r"^    configurer_journal\(\)$", source, re.M)) == 1
