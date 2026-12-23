"""Smoke test — les répliques du pack vocal appelées par le code existent vraiment, et l'annonce de redémarrage marche.

    python -m jarvis_core._smoke_voix_branchee
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MANIFEST = ROOT / "data/voice/cache/jarvis3/manifest.json"


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def main() -> None:
    items = json.loads(MANIFEST.read_text(encoding="utf-8"))
    items = items if isinstance(items, list) else items.get("entries") or items.get("clips")
    events = {x["event"] for x in items}
    code = {f: f.read_text(errors="ignore") for f in (ROOT / "jarvis_core").rglob("*.py") if "_smoke" not in f.name and f.name != "voix.py"}
    called: dict[str, str] = {}
    for f, src in code.items():
        for m in re.finditer(r"(?:cue|say_cached)\(\s*\"([a-z0-9_]+)\"", src):
            called.setdefault(m.group(1), f.name)
        for m in re.finditer(r"say_cached\(\"(mic_on)\" if .*? else \"(mic_off)\"\)", src):
            called.setdefault(m.group(1), f.name)
            called.setdefault(m.group(2), f.name)
    missing = {e: f for e, f in called.items() if e not in events}
    assert not missing, f"répliques appelées mais absentes du pack : {missing}"
    for e in ("device_restarted", "boot_complete", "recovery_restart_ok", "shutdown_services", "recovery_mode_retry", "mic_on", "mic_off",
              "wake_ack_first_of_day", "error_generic", "permission_granted", "recovery_permission_denied", "mission_dev_aborted",
              "mission_dev_name_taken", "mission_dev_agent_start", "mission_dev_permission_push", "mission_dev_deploy_confirm",
              "media_stopped", "diag_start", "privacy_mode", "camera_busy", "mission_dev_decision_saved", "device_connecting",
              "device_connected", "device_unavailable", "mic_test_start", "mic_test_ok", "mic_too_low", "mic_failed"):
        assert e in events, e
    for f in (ROOT.parent / "omarchy/bin/jarvis-annonce",):
        src = f.read_text()
        for e in re.findall(r'clip\("([a-z0-9_]+)"', src) + re.findall(r'"(shutdown_services|recovery_mode_retry)"', src):
            assert e in events, e
    ok(f"{len(called)} répliques appelées par le code : toutes existent dans le pack vocal ({len(events)} événements)")

    # Annonce au retour d'un redémarrage : desktop/cycle.py (depuis le 11/10, l'écran de démarrage et son annonce).
    import types

    from jarvis_core.desktop import cycle as C
    from jarvis_core.desktop import gestures_cam

    played: list[str] = []

    async def say_cached(event, bindings=None):
        played.append(event)
        return True

    async def rien():
        return []
    agent = types.SimpleNamespace(bridge=types.SimpleNamespace(emit=lambda m: None), orch=types.SimpleNamespace(voice_cache=object()),
                                  _mic_open=True, say_cached=say_cached, _reprendre_travaux=rien, _busy=lambda: False,
                                  _thinking=lambda: False, _voix_pipecat=None)
    home = Path(tempfile.mkdtemp())
    marque_vraie, sleep_vrai = C.MARQUE, C.asyncio.sleep

    async def vite(_s):
        await sleep_vrai(0)
    C.MARQUE, C.asyncio.sleep = home / "redemarrage.json", vite
    gestures_cam.last_read[0] = time.monotonic()
    try:
        C.MARQUE.write_text(json.dumps({"t": time.time(), "prevu": True, "genre": "redemarrage"}))
        asyncio.run(C.demarrage(agent))
        assert played == ["device_restarted", "boot_complete"] and not C.MARQUE.exists(), played
        played.clear()
        C.MARQUE.write_text(json.dumps({"t": time.time(), "prevu": False}))
        asyncio.run(C.demarrage(agent))
        assert played == ["recovery_restart_ok", "boot_complete"], played
        played.clear()
        C.MARQUE.write_text(json.dumps({"t": time.time() - 3600, "prevu": True}))
        asyncio.run(C.demarrage(agent))
        assert played == ["boot_complete"], "un vieil arrêt (ordinateur éteint la veille) : seulement « opérationnel »"
    finally:
        C.MARQUE, C.asyncio.sleep = marque_vraie, sleep_vrai
    ok("retour après redémarrage : « Redémarrage effectué. » + « Tous les systèmes sont opérationnels. » ; après erreur : « Réamorçage réussi… » puis « opérationnel » ; démarrage de l'ordinateur : « opérationnel » seul")
    print("tout est vert")


if __name__ == "__main__":
    main()
