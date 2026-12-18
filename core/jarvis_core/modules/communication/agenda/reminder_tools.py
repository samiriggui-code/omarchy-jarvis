"""Rappels à l'heure dite : notés dans le pense-bête Obsidian, dits à voix haute par Jarvis.

Un minuteur systemd utilisateur (survit à un redémarrage du Core) lance, à l'heure dite,
une notification et une consigne à Jarvis par le pont de l'orbe.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text

SCRIPT = Path.home() / ".local/share/jarvis/bin/rappel.sh"
_SCRIPT_TEXT = """#!/usr/bin/env bash
# rappel.sh "<texte de la notification>" "<phrase que Jarvis dit par l'orbe>"
notify-send -u critical -a Jarvis "Rappel" "$1"
printf 'announce %s\\n' "$2" | socat - "UNIX-CONNECT:$XDG_RUNTIME_DIR/jarvis/orb.sock"
"""


def _when(at: str, minutes: int | None) -> datetime | None:
    now = datetime.now()
    if minutes:
        return now + timedelta(minutes=int(minutes))
    m = re.fullmatch(r"\s*(\d{1,2})\s*(?:h|:)\s*(\d{0,2})\s*", at or "")
    if not m:
        return None
    t = now.replace(hour=int(m.group(1)), minute=int(m.group(2) or 0), second=0, microsecond=0)
    return t if t > now else t + timedelta(days=1)


@tool(
    "remind",
    "Rappel à l'heure dite : « rappelle-moi à 15 h d'appeler le garage », « dans 20 minutes, sors le gâteau ». "
    "`at` = heure (« 15h », « 15:30 ») OU `minutes` = dans combien de minutes ; `text` = quoi rappeler. Noté dans le "
    "pense-bête Obsidian (fenêtre épinglée) ; à l'heure dite, notification + tu le dis à voix haute.",
    {"type": "object", "properties": {"at": {"type": "string"}, "minutes": {"type": "integer"}, "text": {"type": "string"}},
     "required": ["text"], "additionalProperties": False},
)
async def remind(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.memoire.memoire.notes_tools import _vault

    when = _when(str(a.get("at") or ""), a.get("minutes"))
    what = str(a.get("text") or "").strip()
    if when is None or not what:
        return _text("il faut une heure (« 15h30 ») ou un nombre de minutes, et ce qu'il faut rappeler", error=True)
    SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    if not SCRIPT.exists():
        SCRIPT.write_text(_SCRIPT_TEXT, encoding="utf-8")
        SCRIPT.chmod(0o755)
    hhmm = when.strftime("%H h %M").replace(" 00", "")
    code, out = await _run("systemd-run", "--user", "--quiet", f"--on-calendar={when:%Y-%m-%d %H:%M:00}",
                           f"--unit=jarvis-rappel-{int(time.time())}", str(SCRIPT), what,
                           f"Monsieur, petit rappel : {what}.")
    if code != 0:
        return _text(f"rappel impossible : {out[-200:]}", error=True)
    v = _vault()
    if v:
        note = v / "Jarvis" / "Pense-bête.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        if not note.exists():
            note.write_text("# Pense-bête\n\nNotes rapides : Jarvis te les rappelle.\n\n", encoding="utf-8")
        with note.open("a", encoding="utf-8") as f:
            f.write(f"- [ ] **{when:%d/%m %H:%M}** — {what}\n")
    return _text(f"rappel programmé à {hhmm} et noté dans le pense-bête")


REMINDER_TOOLS = [remind]

__all__ = ["REMINDER_TOOLS"]
