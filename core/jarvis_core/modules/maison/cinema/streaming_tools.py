"""Netflix, Prime Video, Disney+ et HBO Max DANS l'interface, en petite fenêtre (12/10).

Le moteur de l'interface (WebKitGTK) n'a pas Widevine : ces services y refusent de lire. Ils tournent donc dans un Chromium
(Widevine) à profil dédié, posé SOUS l'interface : la page de l'interface ouvre un « trou » transparent exactement à la place
de son panneau md-streaming, et la surcouche (overlay.py) y place la fenêtre Chromium et laisse passer les clics. Pour le
propriétaire, c'est une fenêtre de l'interface.

Pilotage SANS clic ni clavier : le canal de débogage de Chromium (CDP), local seulement, donne l'état réel de la lecture
(lecture / pause, position, titre) et fait pause / lecture / arrêt. Le profil est séparé du navigateur du propriétaire :
il s'y connecte une fois par service, dans la fenêtre ; Jarvis ne tape jamais d'identifiant ni de mot de passe.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text

PROFIL = Path.home() / ".local/share/jarvis/streaming"
PORT = 9339
WIDEVINE = Path.home() / ".config/chromium/WidevineCdm"

# nom dit → (nom affiché, accueil, recherche)
SERVICES: dict[str, tuple[str, str, str]] = {
    "netflix": ("Netflix", "https://www.netflix.com/browse", "https://www.netflix.com/search?q={}"),
    "prime": ("Prime Video", "https://www.primevideo.com", "https://www.primevideo.com/search/ref=atv_nb_sug?phrase={}"),
    "disney": ("Disney+", "https://www.disneyplus.com/home", "https://www.disneyplus.com/search?q={}"),
    "max": ("HBO Max", "https://play.hbomax.com", "https://play.hbomax.com/search/result?q={}"),
}
ALIAS = {"amazon": "prime", "prime video": "prime", "disney+": "disney", "disney plus": "disney", "hbo": "max",
         "hbo max": "max"}

# État réel de la lecture, lu dans la page du service (la plus grande vidéo).
_ETAT_JS = """(() => { const v = [...document.querySelectorAll('video')].sort((a, b) => b.clientWidth - a.clientWidth)[0];
  return JSON.stringify(v ? { video: true, lecture: !v.paused && !v.ended, position_s: Math.round(v.currentTime),
    duree_s: Math.round(v.duration || 0), titre: document.title } : { video: false, titre: document.title }); })()"""
_CMD_JS = {
    "pause": "document.querySelectorAll('video').forEach(v => v.pause())",
    "resume": "(() => { const v = [...document.querySelectorAll('video')].sort((a, b) => b.clientWidth - a.clientWidth)[0];"
              " return v ? v.play().then(() => 'ok', e => String(e)) : 'aucune vidéo'; })()",
    "stop": "document.querySelectorAll('video').forEach(v => v.pause())",
}


def service_de(nom: str) -> str | None:
    n = nom.strip().lower()
    n = ALIAS.get(n, n)
    return n if n in SERVICES else next((k for k in SERVICES if k in n), None)


def url_de(service: str, titre: str = "") -> str:
    _, accueil, recherche = SERVICES[service]
    return recherche.format(urllib.parse.quote(titre.strip())) if titre.strip() else accueil


def _preparer_profil() -> None:
    """Profil dédié avec Widevine (copié du Chromium du propriétaire : sinon téléchargé au premier lancement)."""
    PROFIL.mkdir(parents=True, exist_ok=True)
    if WIDEVINE.is_dir() and not (PROFIL / "WidevineCdm").exists():
        shutil.copytree(WIDEVINE, PROFIL / "WidevineCdm", symlinks=True)


def _cibles() -> list[dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json", timeout=2) as r:
            return [t for t in json.load(r) if t.get("type") == "page"]
    except (OSError, ValueError):
        return []


async def _cdp(ws_url: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
    import websockets

    async with websockets.connect(ws_url, max_size=4_000_000, open_timeout=4) as ws:
        await ws.send(json.dumps({"id": 1, "method": method, "params": params}))
        while True:
            m = json.loads(await asyncio.wait_for(ws.recv(), 6))
            if m.get("id") == 1:
                return m.get("result") or {"erreur": m.get("error")}


async def _dans(cible: dict[str, Any], js: str) -> Any:
    r = await _cdp(cible["webSocketDebuggerUrl"], "Runtime.evaluate",
                   {"expression": js, "returnByValue": True, "awaitPromise": True, "userGesture": True})
    return (r.get("result") or {}).get("value")


async def _page(cibles: list[dict[str, Any]]) -> dict[str, Any]:
    """La page du service parmi les onglets : une extension ouvre parfois le sien devant, et « pause » partait dans le vide (22/12)."""
    if len(cibles) == 1:
        return cibles[0]
    for c in cibles:
        try:
            if await _dans(c, "!!document.querySelector('video')"):
                return c
        except Exception:  # noqa: BLE001 — un onglet qui ne répond pas n'est pas le film
            continue
    hotes = {(urllib.parse.urlsplit(accueil).hostname or "").removeprefix("www.") for _, accueil, _r in SERVICES.values()}
    return next((c for c in cibles if any((urllib.parse.urlsplit(str(c.get("url") or "")).hostname or "").endswith(h) for h in hotes)), cibles[0])


async def _eval(js: str) -> Any:
    cibles = _cibles()
    return await _dans(await _page(cibles), js) if cibles else None


async def etat() -> dict[str, Any] | None:
    """État réel de la lecture dans la fenêtre de streaming (None : pas de fenêtre)."""
    v = await _eval(_ETAT_JS)
    try:
        return json.loads(v) if isinstance(v, str) else None
    except ValueError:
        return None


async def commande(cmd: str) -> dict[str, Any] | None:
    """pause / resume / stop dans la page, puis l'état réel une seconde après."""
    if not _cibles():
        return None
    await _eval(_CMD_JS[cmd])
    await asyncio.sleep(1.0)
    return await etat()


async def _fenetre() -> dict[str, Any] | None:
    from jarvis_core.socle.util.workspaces import _cmdline, _hypr_json

    for c in await _hypr_json("clients") or []:
        if c.get("pid") and str(PROFIL) in _cmdline(int(c["pid"])):
            return c
    return None


async def _lancer(url: str) -> dict[str, Any] | None:
    from jarvis_core.socle.util.workspaces import _hypr

    cibles = _cibles()
    if cibles:   # déjà ouvert : on change de page, pas de seconde fenêtre
        await _cdp((await _page(cibles))["webSocketDebuggerUrl"], "Page.navigate", {"url": url})
    else:
        _preparer_profil()
        await asyncio.create_subprocess_exec(
            "setsid", "chromium", f"--user-data-dir={PROFIL}", f"--remote-debugging-port={PORT}",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate", f"--app={url}",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    for _ in range(40):
        w = await _fenetre()
        if w:
            a = w["address"]
            # Flottante, sur tous les bureaux, hors de l'écran tant que l'interface n'a pas ouvert sa place.
            if not w.get("floating"):
                await _hypr(f'hl.dsp.window.float({{ window = "address:{a}", action = "enable" }})')
            if not w.get("pinned"):
                await _hypr(f'hl.dsp.window.pin({{ window = "address:{a}" }})')
            if cibles:
                return w
            await _hypr(f'hl.dsp.window.resize({{ window = "address:{a}", x = 720, y = 405, exact = true }})')
            await _hypr(f'hl.dsp.window.move({{ window = "address:{a}", x = -6000, y = 0, exact = true }})')
            return w
        await asyncio.sleep(0.25)
    return None


async def fermer() -> bool:
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.socle.util.workspaces import _hypr

    w = await _fenetre()
    if w:
        await _hypr(f'hl.dsp.window.close({{ window = "address:{w["address"]}" }})')
    ui_hook.show("ui_layout", op="fermer", id="md-streaming")
    return bool(w)


@tool(
    "streaming",
    "Netflix, Prime Video, Disney+ et HBO Max DANS l'interface, en fenêtre (Chromium avec Widevine, posé à la place du "
    "panneau). action ouvrir : service (netflix, prime, disney, max) et titre facultatif (ouvre la recherche du titre) ; "
    "action etat : lecture réelle (lecture / pause, position, titre) ; pause / reprendre / fermer. Agrandir ou réduire : "
    "affichage agrandir / reduire avec id md-streaming. Si le service demande de se connecter : c'est au propriétaire de "
    "le faire dans la fenêtre (une seule fois) — ne tape JAMAIS d'identifiant ni de mot de passe, ne clique pas.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["ouvrir", "etat", "pause", "reprendre", "fermer"]},
        "service": {"type": "string"}, "titre": {"type": "string"}},
     "required": ["action"], "additionalProperties": False},
)
async def streaming(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    action = a["action"]
    if action == "etat":
        e = await etat()
        return _text(json.dumps(e, ensure_ascii=False) if e else "aucune fenêtre de streaming ouverte")
    if action in ("pause", "reprendre"):
        e = await commande("pause" if action == "pause" else "resume")
        if e is None:
            return _text("aucune fenêtre de streaming ouverte", error=True)
        if not e.get("video"):
            return _text("pas de vidéo en cours dans la fenêtre (accueil ou choix du profil) : dis-le simplement.", error=True)
        return _text(("en lecture" if e.get("lecture") else "en pause") + f" — {e.get('titre', '')}")
    if action == "fermer":
        return _text("fenêtre de streaming fermée" if await fermer() else "aucune fenêtre de streaming ouverte")
    # ouvrir
    if _child():
        return _text("c'est un enfant qui parle : demande à un adulte pour Netflix, Prime, Disney+ ou HBO Max.", error=True)
    svc = service_de(str(a.get("service") or ""))
    if not svc:
        return _text("service inconnu : netflix, prime, disney ou max", error=True)
    nom = SERVICES[svc][0]
    w = await _lancer(url_de(svc, str(a.get("titre") or "")))
    if not w:
        return _text(f"{nom} ne s'est pas ouvert (Chromium n'a pas démarré)", error=True)
    ui_hook.show("streaming", service=svc, nom=nom, titre=str(a.get("titre") or ""))
    return _text(f"{nom} ouvert dans l'interface. S'il demande de se connecter ou de choisir un profil, c'est au "
                 "propriétaire de le faire dans la fenêtre (une seule fois). Vérifie avec streaming etat.")


STREAMING_TOOLS = [streaming]

__all__ = ["PROFIL", "STREAMING_TOOLS", "commande", "etat", "fermer", "service_de", "url_de"]
