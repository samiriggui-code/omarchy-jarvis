"""Smoke — chaque brief ouvre sa propre note Obsidian horodatée ; note et fin relisent celle du brief en cours.

Coffre temporaire, aucune interface.

    python -m jarvis_core.tests brief_notes
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


async def main_async() -> None:
    with tempfile.TemporaryDirectory() as d:
        os.environ["JARVIS_OBSIDIAN_VAULT"] = d
        from jarvis_core.modules.corps.soi import presentation

        names = iter(["Brief 2026-10-11 09h00", "Brief 2026-10-11 09h30"])
        presentation._new_name = lambda: next(names)

        presentation.start()
        await presentation.presentation.handler({"action": "note", "text": "premier sujet"})
        first = json.loads((await presentation.presentation.handler({"action": "end"}))["content"][0]["text"])
        assert first["note"] == "Brief 2026-10-11 09h00" and [i["text"] for i in first["notes"]] == ["premier sujet"], first

        presentation.start()
        await presentation.presentation.handler({"action": "note", "text": "second sujet"})
        second = json.loads((await presentation.presentation.handler({"action": "end"}))["content"][0]["text"])
        assert second["note"] == "Brief 2026-10-11 09h30" and [i["text"] for i in second["notes"]] == ["second sujet"], second

        j = Path(d) / "Jarvis"
        a, b = j / "Brief 2026-10-11 09h00.md", j / "Brief 2026-10-11 09h30.md"
        assert a.is_file() and b.is_file(), list(j.iterdir())
        ta, tb = a.read_text(encoding="utf-8"), b.read_text(encoding="utf-8")
        assert "premier sujet" in ta and "second sujet" not in ta
        assert "second sujet" in tb and "premier sujet" not in tb

        # Projets et sujets : une note chacun, réutilisée, empilée (la plus récente en dernier).
        presentation._topics.clear()
        presentation._push = lambda: None
        await presentation.presentation.handler({"action": "sujet", "title": "IchiVol", "text": "voir la volatilité"})
        presentation.observe("mcp__jarvis__project_brief", {"name": "gsms"})
        await presentation.presentation.handler({"action": "sujet", "title": "ichivol", "text": "comparer au mois dernier"})
        st = presentation._stack()
        assert [t["title"] for t in st][-2:] == ["gsms", "IchiVol"], st
        assert st[-1]["items"] == ["voir la volatilité", "comparer au mois dernier"], st
        assert (j / "Sujet IchiVol.md").is_file() and (j / "Projet gsms.md").is_file()
        presentation._topics.clear()                      # « redémarrage » : la note du coffre est relue, pas écrasée
        presentation.topic("IchiVol", "sujet")
        assert presentation._stack()[-1]["items"] == ["voir la volatilité", "comparer au mois dernier"], presentation._stack()
        assert (j / "Sujet IchiVol.md").read_text(encoding="utf-8").count("# IchiVol") == 1
    print("OK — une note neuve par brief, l'ancienne intacte ; sujets et projets empilés, notes réutilisées")


if __name__ == "__main__":
    asyncio.run(main_async())
