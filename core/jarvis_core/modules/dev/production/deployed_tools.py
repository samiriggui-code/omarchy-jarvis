"""Visite en direct des applis déjà déployées (VPS) : chacune en plein écran, sans barre d'adresse,
défilée et parcourue (sections, pages internes) — pour le brief des projets ou à la demande.

Les adresses sont dans ~/.config/jarvis/deployed.json (privé) : {projet: [{name, url}]}.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _spawn, _text

CONF = Path.home() / ".config/jarvis/deployed.json"
WS0 = 2          # les sites en ligne occupent les bureaux 2, 3, 4… (un par site)


def deployed() -> dict[str, list[dict[str, str]]]:
    try:
        return json.loads(CONF.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _reachable(url: str) -> bool:
    """Le site répond-il vraiment ? (sinon Chromium ouvre une fenêtre grise, vide)"""
    from urllib import request

    try:
        with request.urlopen(request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=8) as r:
            return r.status < 500
    except Exception as exc:  # noqa: BLE001
        return getattr(exc, "code", 999) < 500          # 401/403/404 : le serveur répond, la page s'affichera


async def _empty_workspace(taken: set[int]) -> int:
    """Premier bureau (2, 3, 4…) sans fenêtre et pas déjà donné à un site de cette visite."""
    from jarvis_core.brain.mission_launch import _hypr  # noqa: F401
    from jarvis_core.connexions.omarchy import hypr

    used = {w["id"] for w in await hypr.json("j/workspaces", defaut=[]) if w.get("windows")}
    return next((i for i in range(WS0, 10) if i not in used and i not in taken), 9)


async def _close_old_tour_windows(apps: dict[str, list[dict[str, str]]]) -> None:
    """Les fenêtres d'une visite précédente (même site) sont fermées : un seul bureau par site, jamais d'empilement."""
    import re

    from jarvis_core.brain.mission_launch import _clients, _hypr

    hosts = {re.sub(r"^https?://([^/:]+).*", r"\1", x["url"]) for v in apps.values() for x in v}
    for c in await _clients():
        cls = str(c.get("class") or "")
        if cls.startswith("chrome-") and any(h in cls for h in hosts):
            await _hypr(f'hl.dsp.window.close({{ window = "address:{c["address"]}" }})')
    await asyncio.sleep(1)


async def _tour_one(url: str, ws: int) -> bool:
    """Le site s'ouvre dans sa propre fenêtre sur le bureau `ws` (2, 3, 4…), on s'y rend, il défile ; la fenêtre RESTE ouverte, en plein écran."""
    import re

    from jarvis_core.brain.mission_launch import CDP_PORT, SHOW_PROFILE, _clients, _hypr, showcase

    if not await asyncio.to_thread(_reachable, url):          # serveur muet : pas de fenêtre grise
        return False

    host = re.sub(r"^https?://([^/:]+).*", r"\1", url)       # sans le port (Autark : 127.0.0.1:3000)
    SHOW_PROFILE.mkdir(parents=True, exist_ok=True)
    _spawn("chromium", f"--user-data-dir={SHOW_PROFILE}", f"--remote-debugging-port={CDP_PORT}",
           "--remote-allow-origins=http://127.0.0.1", "--no-first-run", "--no-default-browser-check", f"--app={url}")
    addr = ""
    for _ in range(30):                                    # la fenêtre « application » de ce site apparaît
        for c in await _clients():
            if host in str(c.get("class") or "") or host in str(c.get("initialClass") or ""):
                addr = c["address"]
        if addr:
            break
        await asyncio.sleep(1)
    if not addr:
        return False
    w = f"address:{addr}"
    await _hypr(f'hl.dsp.window.move({{ window = "{w}", workspace = "{ws}", follow = false }})')
    await _hypr(f'hl.dsp.focus({{ workspace = "{ws}" }})')       # on se rend sur son bureau
    await asyncio.sleep(2.5)                                     # la page finit de se dessiner avant de défiler
    return await showcase(url, None, music=False, win_addr=addr, leave_open=True)


@tool(
    "app_tour",
    "Visite en direct d'une appli DÉJÀ DÉPLOYÉE (en ligne sur le VPS) : plein écran, sans barre d'adresse, elle "
    "défile et tu parcours ses sections et pages. `project` = nom du projet (IchiVol, 304NotModified, Autark, "
    "gsms-platform ; plusieurs séparés par une virgule) ou « all » pour toutes, l'une après l'autre (chacune est présentée à voix haute par l'outil). "
    "Ne prononce jamais l'adresse ni le domaine. Une appli protégée par connexion montre sa page d'accueil : "
    "tu ne te connectes pas. Sans argument : la liste des applis en ligne.",
    {"type": "object", "properties": {"project": {"type": "string"}}, "additionalProperties": False},
)
async def app_tour(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    apps = deployed()
    want = str(a.get("project") or "").strip()
    if not want:
        return _text(json.dumps({k: [x["name"] for x in v] for k, v in apps.items()}, ensure_ascii=False))
    names = [w.strip().lower() for w in want.split(",") if w.strip()]     # « 304NotModified, Autark » : dans cet ordre, bureaux 2, 3…
    todo = [(p, x) for n in names for p, v in apps.items() for x in v
            if (n == "all" and not x.get("skip_all")) or n in (p.lower(), x["name"].lower())]
    if not todo:
        return _text(f"pas d'appli déployée connue pour « {want} » ; en ligne : {', '.join(apps)}", error=True)
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "close"})
    from jarvis_core.socle.config.foyer import fill

    await _close_old_tour_windows(apps)
    shown, shown_all, taken, down = [], [], set(), []
    for proj, app in todo:
        if not await asyncio.to_thread(_reachable, app["url"]):      # pas de présentation d'un site qui ne répond pas
            down.append(app["name"])
            continue
        from jarvis_core.socle.langue.lang import english

        intro = fill((app.get("pitch_en") if english() else app.get("pitch")) or
                     (f"Here is {app['name']}, live." if english() else f"Voici {app['name']}, en ligne."))
        ws = await _empty_workspace(taken)
        taken.add(ws)
        tour = asyncio.ensure_future(_tour_one(app["url"], ws))
        shown_all.append(app["name"])    # l'appli défile pendant qu'il la présente
        if ui_hook.say is not None:
            try:
                await ui_hook.say(intro)
            except Exception:  # noqa: BLE001
                pass
        if await tour:
            shown.append(app["name"])
        else:
            taken.discard(ws)
            down.append(app["name"])
    from jarvis_core.brain.mission_launch import _hypr

    await _hypr('hl.dsp.focus({ workspace = "1" })')          # retour au bureau 1 ; les sites restent ouverts sur 2, 3, 4
    if ui_hook.emit is not None:
        ui_hook.emit({"t": "ui_cmd", "cmd": "open"})
    if down:
        note = f" INJOIGNABLES (serveur qui ne répond pas, rien d'affiché) : {', '.join(down)} — dis-le simplement à %OWNER%, sans inventer leur contenu."
    else:
        note = ""
    return _text(f"visite faite : {', '.join(shown) or 'aucune appli joignable'} (chacune sur son bureau, en plein écran, que tu peux montrer).{note} Chaque appli a DÉJÀ été présentée à voix "
                 "haute : ne la redécris pas ; une phrase de transition suffit (sans adresse).")


DEPLOYED_TOOLS = [app_tour]

__all__ = ["DEPLOYED_TOOLS", "deployed"]
