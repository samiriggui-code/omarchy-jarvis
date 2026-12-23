"""Les tâches de fond gardées en vie. asyncio n'en tient qu'une référence faible : une boucle lancée par
`ensure_future(...)` sans la garder (rappels, routines, annonces…) pouvait être ramassée en pleine attente, sans un mot."""
from __future__ import annotations

import asyncio
from typing import Any

_VIVANTES: set[asyncio.Task[Any]] = set()


def garder_les_taches(boucle: asyncio.AbstractEventLoop) -> None:
    """Désormais, chaque tâche de cette boucle est gardée jusqu'à sa fin."""

    def fabrique(b: asyncio.AbstractEventLoop, coro: Any, **options: Any) -> asyncio.Task[Any]:
        tache = asyncio.Task(coro, loop=b, **options)
        _VIVANTES.add(tache)
        tache.add_done_callback(_VIVANTES.discard)
        return tache

    boucle.set_task_factory(fabrique)
