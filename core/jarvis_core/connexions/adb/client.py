"""Connexion ADB : le binaire `adb` de ce PC (`JARVIS_ADB`, sinon /usr/bin/adb), lancé sans shell local. Le client
seul : l'outil `android` (liste fermée d'actions, verrou enfant) reste dans `modules/satellites/android/android_tools.py`.
"""

from __future__ import annotations

import asyncio
import os


def adb_bin() -> str:
    return os.environ.get("JARVIS_ADB", "").strip() or "/usr/bin/adb"


async def _adb(*args: str, serie: str = "", timeout: float = 15.0) -> tuple[int, bytes]:
    """adb sur ce PC, sans shell local. Ne lève jamais : (code, sortie brute)."""
    argv = [adb_bin(), *(("-s", serie) if serie else ()), *args]
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, stdin=asyncio.subprocess.DEVNULL
        )
    except OSError as exc:
        return 127, f"adb introuvable ({type(exc).__name__}) : installe android-tools ou règle JARVIS_ADB".encode()
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError:
        proc.kill()
        return 124, b"l'appareil ne repond pas (delai depasse)"
    return proc.returncode or 0, out
