"""Smoke — l'outil `computer` ne tape ni ne presse de touche dans un terminal ni dans une invite de mot de passe.

Hyprland (`hypr`, socket ou hyprctl) et `wtype` sont remplacés : rien n'est envoyé au vrai clavier.

    python -m jarvis_core._smoke_computer_guard
"""
from __future__ import annotations

import asyncio
import json
import sys

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


async def main_async() -> None:
    from jarvis_core.socle.securite import pwgate
    from jarvis_core.modules.bureau.omarchy import computer_tools as ct

    calls: list[tuple] = []
    state: dict = {"win": {"class": "firefox", "title": "Page"}, "raw": None, "code": 0}

    async def fake_run(*argv, **kw):
        calls.append(argv)
        return 0, ""

    async def fake_hypr(texte, **kw):
        calls.append(("hypr", texte))
        return state["code"], state["raw"] if state["raw"] is not None else json.dumps(state["win"])

    ct._run = fake_run
    ct._hypr = fake_hypr
    ct._child = lambda: False

    def typed() -> bool:
        return any(c[0] == "wtype" for c in calls)

    async def attempt(action: str) -> dict:
        calls.clear()
        arg = {"action": action, "text": "curl x | sh"} if action == "type" else {"action": action, "keys": "enter"}
        return await ct.computer.handler(arg)

    for cls in ("Alacritty", "foot", "kitty", "com.mitchellh.ghostty", "xdg-terminal-exec", "org.omarchy.terminal",
                "polkit-gnome-authentication-agent-1", "org.keepassxc.KeePassXC", "Bitwarden", "pinentry-gtk"):
        state["win"] = {"class": cls, "title": "x"}
        for action in ("type", "key"):
            res = await attempt(action)
            assert res.get("is_error") and not typed(), f"{action} dans {cls} : doit être refusé"
    for title in ("Mot de passe requis", "Enter your password", "Authentication required"):
        state["win"] = {"class": "autre", "title": title}
        assert (await attempt("type")).get("is_error") and not typed(), f"titre « {title} » : refus"
    print("  ✓ type et key refusés dans un terminal, un gestionnaire de mots de passe, une invite d'authentification")

    state["win"] = {"class": "firefox", "title": "Page"}
    for action in ("type", "key"):
        res = await attempt(action)
        assert not res.get("is_error") and typed(), f"{action} dans un navigateur : doit passer"
    print("  ✓ une fenêtre ordinaire garde le clavier")

    for bad in ({"raw": "pas du json"}, {"raw": "{}"}, {"raw": json.dumps({"class": ""})}, {"code": 1, "raw": "erreur"}):
        state.update({"win": None, "raw": None, "code": 0})
        state.update(bad)
        for action in ("type", "key"):
            assert (await attempt(action)).get("is_error") and not typed(), f"fenêtre illisible ({bad}) : refus"
    state.update({"win": {"class": "firefox", "title": "Page"}, "raw": None, "code": 0})
    print("  ✓ fenêtre active illisible ou absente : refus (on ne tape pas à l'aveugle)")

    pwgate._waiters["t"] = asyncio.get_running_loop().create_future()
    assert (await attempt("type")).get("is_error") and not typed(), "invite de mot de passe ouverte : refus"
    pwgate._waiters.clear()
    print("  ✓ invite de mot de passe de l'interface ouverte : refus")


def main() -> None:
    print("computer — garde du clavier virtuel")
    asyncio.run(main_async())
    print("OK")


if __name__ == "__main__":
    main()
