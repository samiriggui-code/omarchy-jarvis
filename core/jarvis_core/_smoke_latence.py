"""Mesure de la latence (13/10) : une demande tapée est chronométrée comme une phrase dite, et chaque tour mesuré
s'écrit dans latence.jsonl. Sans micro, sans cerveau ni voix : l'agent est monté à la main, le reste est simulé.

    cd core && .venv/bin/python -m jarvis_core._smoke_latence
"""
from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import time
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Bridge:
    def emit(self, *_a, **_k) -> None:
        pass

    def state(self, *_a, **_k) -> None:
        pass


class Grab(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


async def _scenarios(tmp: Path) -> None:
    from jarvis_core.desktop import agent as A
    from jarvis_core.desktop import journal

    A.LATENCE = tmp / "latence.jsonl"
    journal.log = lambda *_a, **_k: None
    grab = Grab()
    logging.getLogger("jarvis.desktop").addHandler(grab)
    logging.getLogger("jarvis.desktop").setLevel(logging.INFO)

    ag = object.__new__(A.DesktopAgent)                # sans __init__ : ni micro, ni pont, ni caméra
    ag.bridge = Bridge()
    ag._t_heard = ag._t_said = ag._t_reply = 0.0
    ag._narrating = False
    ag._outils_tour = []
    ag._telephone = None                               # tour local (pas celui du téléphone)
    tours: list[str] = []
    ag._start_turn = lambda text, silent=False, hint="": tours.append(text)

    async def rien(*_a, **_k):
        return None

    ag.stop_speaking = rien

    print("1. Une demande tapée démarre le chrono")
    await ag.on_command("say quelle heure est-il ?")
    check("le tour est lancé", tours == ["quelle heure est-il ?"], str(tours))
    check("chrono parti à l'envoi", ag._t_heard > 0 and ag._t_said == ag._t_heard)
    check("origine = clavier", getattr(ag, "_origine", "") == "clavier")

    print("2. La réponse puis la voix sont mesurées et notées")
    ag._t_heard -= 3.0                                 # comme si la demande était partie il y a 3 s
    ag._t_said = ag._t_heard
    ag._outils_tour = ["weather"]
    await ag.on_core_message({"type": "chat_reply", "text": "Il est midi."})
    ligne = next((l for l in grab.lines if l.startswith("latence · réponse prête")), "")
    check("ligne « réponse prête » avec l'origine", ligne.endswith("· clavier") and "après ta phrase (réflexion" in ligne, ligne)

    async def joue(*_a, **_k):
        return None

    ag._play = joue
    ag._play_flux = joue
    try:
        await ag.on_core_message({"type": "tts_audio", "flux": {"texte": "Il est midi.", "voix": "x"}, "text": "Il est midi."})
    except Exception:  # noqa: BLE001 — la lecture elle-même n'est pas l'objet du test
        pass
    ligne = next((l for l in grab.lines if l.startswith("latence · voix")), "")
    check("ligne « voix » avec l'origine", ligne.endswith("· clavier") and "après ta phrase (synthèse" in ligne, ligne)
    rows = [json.loads(l) for l in A.LATENCE.read_text().splitlines()] if A.LATENCE.exists() else []
    check("un tour noté dans latence.jsonl", len(rows) == 1, str(rows))
    if rows:
        r = rows[0]
        check("origine clavier, pas de transcription", r["origine"] == "clavier" and r["transcription"] is None, str(r))
        check("réponse ≈ 3 s, voix ≥ réponse", 2.9 <= r["reponse"] <= 4 and r["voix"] >= r["reponse"], str(r))
        check("voix en flux, 1 outil", r["flux"] is True and r["outils"] == 1, str(r))
    check("chrono remis à zéro après la voix", ag._t_heard == 0.0 and ag._t_reply == 0.0)

    print("3. Rien n'est noté sans chrono (consigne interne, réplique du fastpath)")
    n = len(rows)
    await ag.on_core_message({"type": "chat_reply", "text": "Étape suivante."})
    try:
        await ag.on_core_message({"type": "tts_audio", "flux": {"texte": "x", "voix": "x"}, "text": "x"})
    except Exception:  # noqa: BLE001
        pass
    rows = [json.loads(l) for l in A.LATENCE.read_text().splitlines()]
    check("aucun tour de plus", len(rows) == n, str(len(rows)))


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="jarvis-latence-") as d:
        asyncio.run(_scenarios(Path(d)))
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
