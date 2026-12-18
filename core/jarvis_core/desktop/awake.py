"""Garder la session éveillée pendant que Jarvis travaille avec quelqu'un.

On parle à Jarvis sans toucher clavier ni souris : pour Omarchy, c'est de
l'inactivité, et la session se verrouille au milieu d'un brief. Tant que Jarvis
est actif (brief, vidéo, il écoute / réfléchit / parle, ou un échange il y a
moins de 4 min), on met Omarchy en « rester éveillé » ; ensuite le verrouillage
normal reprend. Si le propriétaire avait lui-même activé « rester éveillé »,
on n'y touche pas.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.awake")
HOLD_S = float(os.environ.get("JARVIS_AWAKE_HOLD_S", "240"))
_MARK = Path.home() / ".local/state/jarvis/awake-held"   # « c'est Jarvis qui a désactivé la veille »


async def _idle(cmd: str) -> str:
    try:
        p = await asyncio.create_subprocess_exec("omarchy-shell", "idle", cmd, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(p.communicate(), 10)
        return out.decode().strip()
    except Exception as exc:  # noqa: BLE001
        logger.debug("omarchy-shell idle %s : %s", cmd, exc)
        return ""


async def _stay_awake_on() -> bool | None:
    try:
        return bool(json.loads(await _idle("status")).get("stayAwake"))
    except Exception:  # noqa: BLE001
        return None


async def run(agent: Any) -> None:
    from .agent import _tour_on

    if _MARK.exists():                        # redémarrage après un arrêt brutal : on rend la veille
        await _idle("enable")
        _MARK.unlink(missing_ok=True)
    last = 0.0
    held = False
    while True:
        now = time.time()
        try:
            if _tour_on() or agent._media_playing or agent._busy():
                last = now
            want = now - last < HOLD_S
            if want and not held:
                if await _stay_awake_on() is False:
                    await _idle("disable")
                    _MARK.parent.mkdir(parents=True, exist_ok=True)
                    _MARK.touch()
                    held = True
                    logger.info("session gardée éveillée (Jarvis actif)")
            elif not want and held:
                if _MARK.exists():
                    await _idle("enable")
                    _MARK.unlink(missing_ok=True)
                held = False
                logger.info("veille normale rétablie")
        except Exception as exc:  # noqa: BLE001
            logger.debug("awake : %s", exc)
        await asyncio.sleep(10)
