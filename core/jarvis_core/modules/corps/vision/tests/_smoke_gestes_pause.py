"""Gestes ✋ pause / ✊ reprise / ☝️ interface (11/10), sans caméra ni son : un faux agent.

    cd core && .venv/bin/python -m jarvis_core._smoke_gestes_pause
"""
from __future__ import annotations

import asyncio
import types

from jarvis_core.modules.corps.soi import presentation
from jarvis_core.desktop import agent as A

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Bridge:
    def __init__(self) -> None:
        self.out: list[dict] = []

    def emit(self, m: dict) -> None:
        self.out.append(m)

    def state(self, s: str) -> None:
        self.out.append({"state": s})

    def level(self, _: float) -> None:
        pass


def fake(**kw):
    a = types.SimpleNamespace(bridge=Bridge(), _player=None, _player_paused=False, _media_playing=False, _capturing=False,
                              wake_enabled=True, _last_reply="", turns=[], paused_calls=[], resumed=[])
    a.__dict__.update(kw)
    for name in ("on_gesture", "_gesture_pause", "_gesture_resume"):
        setattr(a, name, types.MethodType(getattr(A.DesktopAgent, name), a))
    a._GESTURE_LABEL = A.DesktopAgent._GESTURE_LABEL
    a._pause_player = lambda safety=15.0: (a.paused_calls.append(safety), setattr(a, "_player_paused", True))
    a._resume_player = lambda only=None: a.resumed.append(True)
    a._start_turn = lambda text, **k: a.turns.append(text)
    a._thinking = lambda: False
    a._in_followup = lambda: False

    async def stop() -> None:
        a.turns.append("STOP")

    a.stop_speaking = stop
    return a


def main() -> int:
    calls: list[tuple] = []

    async def pc(*args: str) -> str:
        calls.append(args)
        return "Playing" if args == ("status",) else ""

    A._playerctl = pc
    presentation._tour.update(active=False, paused=False)

    a = fake(_player=object())                                   # Jarvis parle
    asyncio.run(a.on_gesture("Open_Palm"))
    check("✋ pendant qu'il parle → sa voix en PAUSE (pas coupée)", a.paused_calls and a.paused_calls[0] >= 300
          and "STOP" not in a.turns, str(a.turns))
    check("✋ → les lecteurs du PC en pause aussi", ("-a", "pause") in calls)
    asyncio.run(a.on_gesture("Closed_Fist"))
    check("✊ → sa voix reprend là où elle était", a.resumed == [True])
    check("✊ → les lecteurs reprennent", ("play",) in calls)

    a = fake(_media_playing=True)
    asyncio.run(a.on_gesture("Open_Palm"))
    check("✋ vidéo de l'interface → media_pause", {"t": "ui_cmd", "cmd": "media_pause"} in a.bridge.out)
    asyncio.run(a.on_gesture("Closed_Fist"))
    check("✊ → media_play", {"t": "ui_cmd", "cmd": "media_play"} in a.bridge.out)

    a = fake()
    asyncio.run(a.on_gesture("Pointing_Up"))
    check("☝️ → l'interface s'ouvre / se ferme", {"t": "ui_cmd", "cmd": "toggle"} in a.bridge.out)

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
