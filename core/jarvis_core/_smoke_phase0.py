"""La série de base du Jarvis d'Omarchy (ex-« Phase 0 » du NUC, refaite le 4/11).

Usage (depuis core/, venv) :
  python -m jarvis_core._smoke_phase0
  python -m jarvis_core._smoke_phase0 --ws   # inclut smokes WS si Core écoute

Gate refactor : tous les smokes offline doivent passer avant extraction __init__.py.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]

# La série de base du Jarvis d'Omarchy (4/11) : le socle d'aujourd'hui. Les smokes de l'ancienne « Phase 0 » du NUC
# (bus, surfaces, gestes et métriques du HUD, superviseur, WebSocket 8765) sont archivés dans
# core/archives/tests-avant-omarchy/ : le Jarvis d'Omarchy n'exécute plus leur code.
OFFLINE_SMOKES: list[str] = [
    "jarvis_core._smoke_imports_differes",
    "jarvis_core._smoke_desktop_core",
    "jarvis_core._smoke_modules",
    "jarvis_core._smoke_manifestes",
    "jarvis_core._smoke_config",
    "jarvis_core._smoke_secrets",
    "jarvis_core._smoke_ecoute",
    "jarvis_core._smoke_barge_in",
    "jarvis_core._smoke_flux",
    "jarvis_core._smoke_phrases",
    "jarvis_core._smoke_critique",
    "jarvis_core._smoke_owner_gate",
    "jarvis_core.auth._smoke",
    "jarvis_core.auth._smoke_login",
    "jarvis_core._smoke_face_multi",
    "jarvis_core._smoke_auth_multi",
    # _smoke_auth_biometrics : testait auth.voice_phrase, sorti du paquet le 17/11 (core/archives/ancien-monde).
    "jarvis_core._smoke_capabilities",
    "jarvis_core._smoke_tool_events",
    "jarvis_core.modules.satellites.registre.tests._smoke_devices",
    "jarvis_core.modules.satellites.registre.tests._smoke_satellites",
    "jarvis_core.modules.satellites.android.tests._smoke_tablette",
    "jarvis_core.modules.maison.appareils.tests._smoke_appareils",
]

# L'ancien WebSocket du HUD (8765) n'existe plus : plus de smokes « WS ».
WS_SMOKES: list[str] = []


def _run_module(mod: str, *, env: dict[str, str]) -> None:
    print(f"\n-- {mod} --")
    rc = subprocess.call(
        [sys.executable, "-m", mod],
        cwd=str(ROOT),
        env=env,
    )
    if rc != 0:
        raise SystemExit(rc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase 0 smokes Core")
    parser.add_argument(
        "--ws",
        action="store_true",
        help="Inclure smokes WebSocket (Core doit tourner)",
    )
    parser.add_argument(
        "--ws-only",
        action="store_true",
        help="Uniquement smokes WS",
    )
    args = parser.parse_args(argv)

    env = os.environ.copy()
    print("SÉRIE DE BASE - Jarvis d'Omarchy")
    print(f"python={sys.executable}")

    if not args.ws_only:
        for mod in OFFLINE_SMOKES:
            _run_module(mod, env=env)

    if args.ws or args.ws_only:
        ws = env.get("JARVIS_CORE_WS", "ws://127.0.0.1:8765")
        print(f"\n-- WS smokes · {ws} --")
        for mod in WS_SMOKES:
            _run_module(mod, env=env)

    print("\nPHASE 0 smokes : ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
