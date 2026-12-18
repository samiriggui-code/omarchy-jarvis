"""Journal des événements de la voix (14/10) : de quoi MESURER le barge-in, le réveil et le micro avant d'y toucher.

Une ligne JSON par événement dans ~/.local/state/jarvis/voix.jsonl (JARVIS_VOIX_LOG_PATH pour un autre chemin) :
  {"t": 1760443200.12, "ev": "barge_candidate", "gen": 4, "prob": 0.83, "rms": 912, "echo": 310}

Événements : mic_open, mic_error, mic_silence, mic_stall, mic_overflow (résumé par minute), wake (accepté ou refusé, et
pourquoi), barge_candidate, barge_echo (écarté par la corrélation), barge_rejected (raison), barge_confirmed,
capture_end, stt, voice_ignored, speak_start, speak_end (durée entendue, coupée ou non).

Jamais d'audio ni de transcription : des nombres, des raisons, des longueurs. Le bilan : `jarvis-voix-bilan`.
Le fichier tourne à 5 Mo (voix.jsonl.1). Jamais bloquant, ne lève jamais. ``JARVIS_VOIX_LOG=0`` le coupe.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

MAX_BYTES = 5 * 1024 * 1024
_lock = threading.Lock()


def enabled() -> bool:
    return os.environ.get("JARVIS_VOIX_LOG", "1").strip() != "0"


def path() -> Path:
    p = os.environ.get("JARVIS_VOIX_LOG_PATH", "").strip()
    return Path(p) if p else Path.home() / ".local/state/jarvis/voix.jsonl"


def log(ev: str, **fields: Any) -> None:
    """Un événement. Les flottants sont arrondis (lisibles, petits) ; les valeurs non JSON deviennent du texte."""
    if not enabled():
        return
    row: dict[str, Any] = {"t": round(time.time(), 3), "ev": ev}
    for k, v in fields.items():
        row[k] = round(v, 3) if isinstance(v, float) else v
    try:
        line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
        p = path()
        with _lock:
            p.parent.mkdir(parents=True, exist_ok=True)
            try:
                if p.stat().st_size > MAX_BYTES:
                    p.replace(p.with_name(p.name + ".1"))
            except FileNotFoundError:
                pass
            with p.open("a", encoding="utf-8") as f:
                f.write(line)
    except (OSError, TypeError, ValueError):
        pass


def read(p: Path | None = None) -> list[dict[str, Any]]:
    """Les événements du fichier (et de sa rotation), du plus ancien au plus récent ; les lignes abîmées sont sautées."""
    p = p or path()
    rows: list[dict[str, Any]] = []
    for f in (p.with_name(p.name + ".1"), p):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and "ev" in row:
                rows.append(row)
    return rows
