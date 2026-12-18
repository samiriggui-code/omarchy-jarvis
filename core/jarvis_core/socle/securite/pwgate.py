"""Fenêtre de mot de passe dans l'interface — l'autorisation du propriétaire avant une commande ou un test.

Le mot de passe est tapé par le propriétaire dans une fenêtre de l'interface (le clavier n'est donné à l'interface que le
temps de la saisie), part par le socket local de l'orbe (accessible à son seul utilisateur), est vérifié par `sudo -S -v`
puis OUBLIÉ. Jamais journalisé, jamais envoyé au cerveau (Claude), jamais écrit sur le disque.
"""
from __future__ import annotations

import asyncio
import base64
import secrets
from typing import Any

_waiters: dict[str, asyncio.Future[str]] = {}


def pending() -> bool:
    """Une invite de mot de passe attend sa réponse (le clavier virtuel de `computer` est alors interdit)."""
    return any(not f.done() for f in _waiters.values())


def submit(arg: str) -> None:
    """Appelé par l'orbe : « <id> <base64> » (base64 vide = refus)."""
    try:
        pid, _, b64 = arg.strip().partition(" ")
        fut = _waiters.get(pid)
        if fut is not None and not fut.done():
            fut.set_result(base64.b64decode(b64.encode()).decode("utf-8", "ignore") if b64 else "")
    except Exception:  # noqa: BLE001 — pas de trace : elle pourrait contenir l'argument
        pass


async def _verify(password: str) -> bool:
    # Le Core tourne en NoNewPrivileges (durcissement) : sudo y refuse toujours de s'élever. La vérification part donc
    # dans une unité transitoire du gestionnaire utilisateur (sans ce drapeau), stdin relié par --pipe.
    proc = await asyncio.create_subprocess_exec("systemd-run", "--user", "--pipe", "--quiet", "--collect",
                                                "sudo", "-S", "-k", "-p", "", "-v", stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        await asyncio.wait_for(proc.communicate((password + "\n").encode()), 15)
    except asyncio.TimeoutError:
        proc.kill()
        return False
    finally:
        password = ""      # noqa: F841
    return proc.returncode == 0


async def saisir(reason: str, title: str, timeout: float = 180.0) -> str:
    """Mot de passe d'une AUTRE machine (le Pi du salon…) : tapé dans la même fenêtre, rendu tel quel à l'appelant qui
    l'utilise aussitôt puis l'oublie (pas de vérification sudo locale : ce n'est pas celui de ce PC). « » = refus."""
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return ""
    pid = secrets.token_hex(4)
    ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    _waiters[pid] = fut
    ui_hook.show("password_prompt", id=pid, title=title, reason=reason, error=False)
    try:
        return await asyncio.wait_for(fut, timeout)
    except asyncio.TimeoutError:
        return ""
    finally:
        _waiters.pop(pid, None)
        ui_hook.show("password_prompt", id=pid, done=True, ok=True)


async def ask(reason: str, title: str = "Autorisation", timeout: float = 180.0) -> bool:
    """Ouvre la fenêtre, attend le mot de passe (3 essais), rend True s'il est bon."""
    from jarvis_core.socle.util import ui_hook

    if ui_hook.emit is None:
        return False
    pid = secrets.token_hex(4)
    ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    ok, error = False, False
    try:
        for _ in range(3):
            fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()
            _waiters[pid] = fut
            ui_hook.show("password_prompt", id=pid, title=title, reason=reason, error=error)
            try:
                pw = await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError:
                break
            if not pw:
                break                                   # refus (Échap / bouton)
            ok = await _verify(pw)
            pw = ""
            if ok:
                break
            error = True
    finally:
        _waiters.pop(pid, None)
        ui_hook.show("password_prompt", id=pid, done=True, ok=ok)
    from jarvis_core.brain.voix import cue

    cue("permission_granted" if ok else "recovery_permission_denied")    # « Autorisation accordée. » / « Élévation refusée. »
    return ok
