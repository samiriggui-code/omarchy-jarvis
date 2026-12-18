"""Outils bureau, deuxième lot : fenêtres, écran, presse-papiers, recherche,
mode film, son, plugins du shell Omarchy (IPC), notifications, usage IA.

Même règle que ``omarchy_tools`` : commandes bornées, pas de shell, chaque
appel IPC passe par une liste blanche (cible, fonction).
"""
from __future__ import annotations

import base64
import json
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from claude_agent_sdk import tool

from jarvis_core.connexions.omarchy import hypr
from jarvis_core.socle.securite import owner_gate
from jarvis_core.socle.util._proc import _child, _run, _spawn, _text

_STATE = Path.home() / ".local/state/omarchy"
_QS = ("qs", "-p", "/usr/share/omarchy/shell", "ipc", "call")


async def _hypr(dispatch: str) -> tuple[int, str]:
    """Dispatcher Hyprland (config Lua : `hl.dsp.*`), par son socket (repli hyprctl)."""
    return await hypr.dispatch(dispatch)


async def _ipc(target: str, function: str, *args: str) -> tuple[int, str]:
    return await _run(*_QS, target, function, *args)


# ── Fenêtres ────────────────────────────────────────────────────────────────

_WINDOW_DISPATCH = {
    "close": "hl.dsp.window.close()",
    "fullscreen": 'hl.dsp.window.fullscreen({ mode = "fullscreen" })',
    "maximize": 'hl.dsp.window.fullscreen({ mode = "maximized" })',
    "float": 'hl.dsp.window.float({ action = "toggle" })',
    "hide": 'hl.dsp.window.move({ workspace = "special:scratchpad", follow = false })',
    "show_hidden": 'hl.dsp.workspace.toggle_special("scratchpad")',
}


@tool(
    "window",
    "Gère les fenêtres (Hyprland, sans boutons). action : list (fenêtres ouvertes), "
    "close, fullscreen (bascule), maximize, float (fenêtre libre), hide (envoie dans le "
    "tiroir caché), show_hidden (ouvre/ferme le tiroir), focus (met `app` au premier plan), "
    "move (envoie la fenêtre sur le bureau `workspace`), workspace (va au bureau `workspace`), "
    "close_all (ferme TOUT — refusé tant que le propriétaire n'a pas dit « oui » à voix haute ; rappelle ensuite). `app` (ex. chromium, code, "
    "youtube) cible une fenêtre précise ; sinon la fenêtre active.",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": [
                "list", "close", "fullscreen", "maximize", "float", "hide", "show_hidden",
                "focus", "move", "workspace", "close_all"]},
            "app": {"type": "string"},
            "workspace": {"type": "integer", "minimum": 1, "maximum": 10},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def window(a: dict[str, Any]) -> dict[str, Any]:
    if _child() and a.get("action") == "close_all":
        return _text("c'est un enfant qui parle : ça attendra papa ou maman.", error=True)
    action = a["action"]
    app = str(a.get("app") or "").strip()
    ws = a.get("workspace")

    if action == "list":
        _, out = await hypr.executer("j/clients")
        try:
            rows = [
                f"{c['class']} — {c['title'][:60]} (bureau {c['workspace']['name']})"
                for c in json.loads(out) if c.get("mapped", True)
            ]
        except Exception:  # noqa: BLE001
            return _text("liste des fenêtres illisible", error=True)
        return _text("\n".join(rows) or "aucune fenêtre ouverte")
    if action == "close_all":
        if refus := owner_gate.require("window_close_all", what="la fermeture de TOUTES les fenêtres"):
            return _text(refus)
        code, out = await _run("omarchy-hyprland-window-close-all")
        return _text(out.strip() or "toutes les fenêtres sont fermées", error=code != 0)
    if action == "workspace":
        if not ws:
            return _text("numéro de bureau manquant", error=True)
        code, out = await _hypr(f'hl.dsp.focus({{ workspace = "{int(ws)}" }})')
        return _text(f"bureau {ws}" if code == 0 else out, error=code != 0)

    if app:
        if not re.fullmatch(r"[\w .-]{1,40}", app):
            return _text("nom d'application invalide", error=True)
        code, out = await _run("omarchy", "hyprland", "focus", "app", app)
        if code != 0:
            return _text(f"aucune fenêtre « {app} » ouverte", error=True)
    if action == "focus":
        return _text(f"{app} au premier plan" if app else "précise l'application", error=not app)
    if action == "move":
        if not ws:
            return _text("numéro de bureau manquant", error=True)
        code, out = await _hypr(f'hl.dsp.window.move({{ workspace = "{int(ws)}" }})')
        return _text(f"fenêtre envoyée sur le bureau {ws}" if code == 0 else out, error=code != 0)

    code, out = await _hypr(_WINDOW_DISPATCH[action])
    return _text("ok" if code == 0 else out.strip(), error=code != 0)


# ── Écran ───────────────────────────────────────────────────────────────────

async def _taille_bureau() -> tuple[float, float]:
    """Largeur et hauteur du bureau entier (tous les écrans), en pixels logiques d'Hyprland."""
    code, out = await _run("hyprctl", "-j", "monitors")
    try:
        ms = json.loads(out) if code == 0 else []
        largeur = max(m["x"] + m["width"] / (m.get("scale") or 1) for m in ms) - min(m["x"] for m in ms)
        hauteur = max(m["y"] + m["height"] / (m.get("scale") or 1) for m in ms) - min(m["y"] for m in ms)
        return float(largeur), float(hauteur)
    except (ValueError, KeyError, TypeError):
        return 1920.0, 1080.0


@tool(
    "screen_look",
    "Regarde l'écran : capture de tout l'écran rendue en image pour que tu la voies. "
    "Pour « qu'est-ce qu'il y a sur mon écran », « lis-moi ça », « résume cette page ».",
    {},
)
async def screen_look(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.modules.bureau.omarchy import computer_tools

    moniteurs = await _taille_bureau()
    s = round(computer_tools.echelle_pour(*moniteurs), 4)
    computer_tools.retenir_echelle(s)
    with tempfile.TemporaryDirectory() as tmp:
        shot = Path(tmp) / "screen.jpg"
        code, out = await _run("grim", "-t", "jpeg", "-q", "75", "-s", str(s), str(shot))
        if code != 0 or not shot.exists():
            return _text(f"capture impossible : {out.strip()}", error=True)
        data = base64.b64encode(shot.read_bytes()).decode()
    return {"content": [{"type": "image", "data": data, "mimeType": "image/jpeg"}]}


# ── Presse-papiers ──────────────────────────────────────────────────────────

@tool(
    "clipboard",
    "Presse-papiers : read (lit ce qui est copié) ou write (copie `text`).",
    {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["read", "write"]},
            "text": {"type": "string"},
        },
        "required": ["action"],
        "additionalProperties": False,
    },
)
async def clipboard(a: dict[str, Any]) -> dict[str, Any]:
    if a["action"] == "read":
        code, out = await _run("wl-paste", "--no-newline", "--type", "text")
        return _text(out[:4000] if code == 0 and out else "le presse-papiers est vide")
    text = str(a.get("text") or "")
    if not text:
        return _text("rien à copier", error=True)
    import asyncio

    proc = await asyncio.create_subprocess_exec("wl-copy", stdin=asyncio.subprocess.PIPE)
    await proc.communicate(text.encode())
    return _text("copié")


# ── Recherche dans les web-apps ─────────────────────────────────────────────

_SEARCH = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "itinerary": "https://www.google.com/maps/dir/?api=1&destination={q}",
    "google": "https://www.google.com/search?q={q}",
}


@tool(
    "search_open",
    "Ouvre directement une recherche à l'écran : youtube (vidéos), maps (un lieu), "
    "itinerary (itinéraire vers `query` depuis ici), google.",
    {
        "type": "object",
        "properties": {
            "site": {"type": "string", "enum": sorted(_SEARCH)},
            "query": {"type": "string"},
        },
        "required": ["site", "query"],
        "additionalProperties": False,
    },
)
async def search_open(a: dict[str, Any]) -> dict[str, Any]:
    url = _SEARCH[a["site"]].format(q=quote_plus(str(a["query"]).strip()))
    if a["site"] in ("youtube", "maps", "itinerary"):
        _spawn("omarchy-launch-webapp", url)  # même fenêtre que les web-apps YouTube / Maps
    else:
        _spawn("omarchy", "launch", "browser", url)
    return _text(f"ouvert : {url}")


# ── Mode film / son ─────────────────────────────────────────────────────────

@tool(
    "movie_mode",
    "Mode film : on = lumière nocturne coupée, notifications silencieuses, écran "
    "toujours allumé ; off = retour à la normale.",
    {
        "type": "object",
        "properties": {"state": {"type": "string", "enum": ["on", "off"]}},
        "required": ["state"],
        "additionalProperties": False,
    },
)
async def movie_mode(a: dict[str, Any]) -> dict[str, Any]:
    on = a["state"] == "on"
    if on:
        await _ipc("nightlight", "disable")
    await _ipc("notifications", "setDnd", "on" if on else "off")
    await _run("omarchy", "toggle", "idle", "stay-awake" if on else "allow-idle")
    return _text("mode film activé" if on else "mode film désactivé")


@tool(
    "veille",
    "« Mets-toi en veille », « dors », « laisse-nous », « je ne te parle plus », « tais-toi un moment » : après ta réponse "
    "(une phrase courte, ex. « En veille. Dites Jarvis pour me réveiller. »), tu n'écoutes plus la suite de la "
    "conversation ; seul ton nom te réveille. Le micro reste ouvert — ne le coupe JAMAIS pour ça.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def veille(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.standby is None:
        return _text("veille indisponible ici", error=True)
    ui_hook.standby()
    return _text("en veille après ta réponse : seul « Jarvis » te réveille")


# ── Plugins du shell (IPC) ──────────────────────────────────────────────────

_IPC_ALLOWED: dict[str, set[str]] = {
    "flightline": {"status", "open", "close", "toggle", "home", "world", "find", "track", "zoomIn", "zoomOut"},
    "notifications": {"isDnd", "setDnd", "dismissAll", "clear"},
    "nightlight": {"status", "enable", "disable", "toggle"},
    "idle": {"status"},
    "lock": {"isLocked"},
    "media": {"status", "playPause", "next", "previous", "sourceSwitch"},
    "omarchy.weather": {"toggle"},
    "omarchy.network": {"toggle", "speedTest", "showQr"},
    "omarchy.bluetooth": {"toggle", "toggleBluetooth"},
    "omarchy.audio": {"toggle"},
    "omarchy.clock": {"toggle"},
    "omarchy.agents": {"toggle"},
}


@tool(
    "shell_plugin",
    "Pilote les plugins de la barre Omarchy. Cibles et fonctions : "
    + "; ".join(f"{t} ({', '.join(sorted(f))})" for t, f in _IPC_ALLOWED.items())
    + ". flightline = avions en direct (status : nombre au-dessus de la maison ; "
    "find/track `arg` = vol ou compagnie). toggle sur omarchy.* ouvre le panneau à l'écran "
    "(météo, réseau, bluetooth, son, calendrier, usage IA). setDnd `arg` = on|off.",
    {
        "type": "object",
        "properties": {
            "target": {"type": "string", "enum": sorted(_IPC_ALLOWED)},
            "function": {"type": "string"},
            "arg": {"type": "string"},
        },
        "required": ["target", "function"],
        "additionalProperties": False,
    },
)
async def shell_plugin(a: dict[str, Any]) -> dict[str, Any]:
    target, fn = a["target"], str(a["function"])
    if fn not in _IPC_ALLOWED.get(target, set()):
        return _text(f"{target}.{fn} non autorisé", error=True)
    args = [str(a["arg"])[:80]] if a.get("arg") else []
    code, out = await _ipc(target, fn, *args)
    return _text(out.strip()[:3000] or "ok", error=code != 0)


# ── Lectures : notifications, usage IA ──────────────────────────────────────

@tool("notifications_read", "Lit les dernières notifications reçues (les plus récentes d'abord).", {})
async def notifications_read(_: dict[str, Any]) -> dict[str, Any]:
    hist = _STATE / "notifications/history"
    rows = []
    for f in sorted(hist.glob("*.json"), reverse=True)[:10]:
        try:
            n = json.loads(f.read_text())
        except Exception:  # noqa: BLE001
            continue
        rows.append(f"[{n.get('app')}] {n.get('summary')} — {n.get('body', '')[:150]}")
    return _text("\n".join(rows) or "aucune notification")


@tool("ai_usage", "Consommation des agents IA (Claude Code, Codex…) : limites de session et de semaine.", {})
async def ai_usage(_: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for f in sorted((_STATE / "agents/usage").glob("*.json")):
        try:
            u = json.loads(f.read_text())
        except Exception:  # noqa: BLE001
            continue
        if not u.get("ready"):
            continue
        limits = ", ".join(f"{lim['label']} {round(lim['percent'] * 100)} %" for lim in u.get("limits", []))
        rows.append(f"{u.get('name')} : {limits or 'pas de limite connue'}")
    return _text("\n".join(rows) or "aucune donnée d'usage")


# ── Réseau local (plugin My Network) ────────────────────────────────────────

_NETSCAN = Path.home() / ".config/omarchy/plugins/nosignal.network-scan/scan.sh"


@tool(
    "network_scan",
    "Balaye le réseau local et liste chaque appareil : IP, nom, fabricant, modèle, "
    "ports ouverts, routeur, ce PC. mode fast (instantané, appareils déjà vus) ou "
    "deep (balayage complet ~15 s, trouve tout). Pour « qui est sur mon réseau », "
    "« est-ce que la TV est connectée », « quel est l'IP de… ».",
    {
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": ["fast", "deep"]}},
        "additionalProperties": False,
    },
)
async def network_scan(a: dict[str, Any]) -> dict[str, Any]:
    if not _NETSCAN.is_file():
        return _text("le plugin My Network n'est pas installé", error=True)
    mode = a.get("mode") or "deep"
    code, out = await _run("sh", str(_NETSCAN), mode, timeout=90, limit=200_000)
    devices, net = [], {}
    for line in out.splitlines():
        tag, _, payload = line.partition(" ")
        try:
            if tag == "##IF":
                net = json.loads(payload)
            elif tag == "##DEV":
                d = json.loads(payload)
                role = " (routeur)" if d.get("gw") else " (ce PC)" if d.get("self") else ""
                ports = ",".join(map(str, d.get("ports") or []))
                devices.append(
                    f"{d['ip']}{role} · {d.get('name') or '?'} · {d.get('vendor') or '?'}"
                    + (f" · {d['model']}" if d.get("model") else "")
                    + (f" · ports {ports}" if ports else "")
                )
        except ValueError:
            continue
    if not devices:
        return _text(f"scan vide ({out.strip()[:200] or code})", error=True)
    head = f"réseau {net.get('cidr', '?')} — {len(devices)} appareils"
    return _text(head + "\n" + "\n".join(devices))


# ── Interface JARVIS : fenêtres média et décor ─────────────────────────────

async def youtube_source(q: str) -> dict[str, Any] | None:
    """La vidéo YouTube pour cette recherche : {id, title, src} (src = MP4 en cache pour une vidéo courte, lue par le
    lecteur de l'interface ; None sinon). None : rien trouvé."""
    import sys

    code, out = await _run(sys.executable, "-m", "yt_dlp", "--no-warnings", "--flat-playlist", "--print",
                           "%(id)s\t%(duration)s\t%(title)s", f"ytsearch5:{q}", timeout=40)
    rows = [(l.split("\t", 2) + ["", ""])[:3] for l in out.strip().splitlines() if l.count("\t") >= 2]
    if not rows:
        return None

    def _dur(r: list[str]) -> float:
        try:
            return float(r[1])
        except ValueError:
            return 0.0
    # Une vidéo courte (≤ 20 min) parmi les 5 premières : lisible tout de suite dans l'interface.
    vid, dur, title = next((r for r in rows if 0 < _dur(r) <= 20 * 60), rows[0])
    # L'interface (WebKit) lit mal le lecteur intégré de YouTube : une vidéo courte
    # est téléchargée en MP4 (image + son, 720p max) et lue par son propre lecteur.
    src = None
    try:
        short = 0 < float(dur or 0) <= 40 * 60
    except ValueError:
        short = False
    if short:
        cache = Path.home() / ".cache/jarvis/youtube"
        cache.mkdir(parents=True, exist_ok=True)
        f = cache / f"{vid}.mp4"
        if not f.is_file():
            await _run(sys.executable, "-m", "yt_dlp", "-q", "--no-warnings",
                       "-f", "bv*[vcodec^=avc1][height<=720]+ba[ext=m4a]/b[ext=mp4]",
                       "--merge-output-format", "mp4", "-o", str(cache / "%(id)s.%(ext)s"),
                       f"https://www.youtube.com/watch?v={vid}", timeout=180)
        if f.is_file():
            src = f"/youtube/{vid}.mp4"
    return {"id": vid, "title": title, "src": src}


@tool(
    "youtube_play",
    "Joue une vidéo YouTube DANS l'interface JARVIS (petite fenêtre de lecture) : `query` = "
    "ce qu'il faut chercher (« Inoxtag Everest »). La première vidéo trouvée démarre.",
    {"query": str},
)
async def youtube_play(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    q = str(a.get("query") or "").strip()
    if not q:
        return _text("recherche vide", error=True)
    v = await youtube_source(q)
    if v is None:
        return _text(f"aucune vidéo trouvée pour « {q} »", error=True)
    vid, title, src = v["id"], v["title"], v["src"]
    if not ui_hook.show("youtube", id=vid, title=title, src=src):
        _spawn("omarchy-launch-webapp", f"https://www.youtube.com/watch?v={vid}")
        return _text(f"ouvert dans YouTube : {title}")
    return _text(f"lecture dans l'interface : {title}")


@tool(
    "flight_map",
    "Affiche dans l'interface JARVIS la carte des avions en direct autour de la maison "
    "(« montre-moi la carte des vols »).",
    {},
)
async def flight_map(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    if not ui_hook.show("flights"):
        _spawn("omarchy-launch-webapp", "https://globe.adsb.lol/")
        return _text("carte des vols ouverte dans le navigateur")
    return _text("carte des vols affichée")


@tool(
    "ambiance",
    "Change le DÉCOR de l'interface JARVIS : image de fond sur le thème de la conversation et "
    "teinte. À utiliser d'office dès qu'un sujet s'y prête (histoire, pays, voyage, nature, "
    "espace, film…) : `query` = le titre d'un article Wikipédia anglais dont l'image illustre le sujet "
    "(« Giza pyramid complex », « Tutankhamun's mask », « Colosseum »), ou le chemin absolu d'une image locale "
    "(.jpg/.jpeg/.png/.webp dans ~/Pictures, ~/Images, ~/Downloads ou ~/Documents), `color` optionnel (#rrggbb). "
    "`query` vide = décor normal.",
    {
        "type": "object",
        "properties": {"query": {"type": "string"}, "color": {"type": "string"}},
        "additionalProperties": False,
    },
)
async def ambiance(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    q = str(a.get("query") or "").strip()
    color = str(a.get("color") or "").strip()
    if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = ""
    if q.startswith("/"):                   # image du disque : servie par le relais sous un jeton, jamais le chemin brut
        from pathlib import Path

        from jarvis_core.modules.corps.interface.display_tools import _local

        roots = [Path.home() / d for d in ("Pictures", "Images", "Downloads", "Documents")]
        url = _local(q, roots) if Path(q).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") else None
        if url is None:
            return _text(f"image refusée : introuvable, hors de ~/Pictures, ~/Images, ~/Downloads, ~/Documents "
                         f"ou pas en .jpg/.jpeg/.png/.webp ({q})")
        ui_hook.show("ambiance", query=url, color=color)
        return _text(f"décor : {Path(q).name}")
    ui_hook.show("ambiance", query=q, color=color)
    return _text(f"décor : {q or 'normal'}")


DESKTOP_PLUS_TOOLS = [
    window, screen_look, clipboard, search_open, movie_mode, veille,
    shell_plugin, notifications_read, ai_usage, network_scan,
    youtube_play, flight_map, ambiance,
]

__all__ = ["DESKTOP_PLUS_TOOLS"]
