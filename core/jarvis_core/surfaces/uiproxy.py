"""Petit relais HTTP pour l'interface, sur le port du pont WebSocket.

  GET /plex/poster/<ratingKey>   affiche (vignette 240×360) — le jeton Plex
                                 reste ici, jamais dans la page
  GET /diagram/<projet>          diagramme Archify du projet (HTML autonome,
                                 ~/.local/share/jarvis/diagrams/<projet>.html)
  GET /shot/<nom>.png            capture d'Omarchy pour la présentation de Jarvis
                                 (~/.local/share/jarvis/shots)
  GET /flightline/frame          image du globe Flightline (plugin Omarchy) : le
                                 panneau est ouvert à la première demande, capturé
                                 à chaque appel, refermé 8 s après la dernière
  GET /adsb/<lat>/<lon>/<nm>     avions en direct (api.adsb.lol, sans CORS côté
                                 source : relayé ici pour la carte des vols)
  GET /plex/stream/<ratingKey>   redirection vers le flux HLS du transcodeur
                                 (lecteur vidéo de l'interface ; le jeton est
                                 dans l'URL du flux, comme pour le Cast, et ne
                                 sort pas de la machine)
  GET /satellite/etat.json       état réel du satellite du salon (Pi), sans adresse
  GET /satellite/camera.jpg      image de sa caméra, lue à l'instant (aperçu en direct)
  GET /monde/situation.json      salle de situation : séismes, catastrophes, feux, avions près de la maison, chaque
                                 couche avec sa source et sa fraîcheur (brain/monde_tools.py ; cache côté osint/)
  GET /meteo/maison.json         température et ciel du moment à la maison réglée ({t, code, city}) ; 404 si elle
                                 n'est pas réglée. L'interface n'appelle plus aucun service de position par IP.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from http import HTTPStatus
from typing import Any
from urllib import parse, request

from websockets.datastructures import Headers
from websockets.http11 import Response

logger = logging.getLogger("jarvis.uiproxy")
_KEY = re.compile(r"^/plex/(poster|stream)/(\d{1,12})$")
_ADSB = re.compile(r"^/adsb/(-?\d{1,3}(?:\.\d+)?)/(-?\d{1,3}(?:\.\d+)?)/(\d{1,3})$")
_cache: dict[str, bytes] = {}


def _plex() -> tuple[str, str]:
    return os.environ.get("JARVIS_PLEX_URL", "").rstrip("/"), os.environ.get("JARVIS_PLEX_TOKEN", "")


def _get(url: str, token: str, accept: str = "application/json") -> bytes:
    req = request.Request(url, headers={"X-Plex-Token": token, "Accept": accept})
    with request.urlopen(req, timeout=8) as r:
        return r.read()


def _poster(key: str) -> bytes:
    if key in _cache:
        return _cache[key]
    base, tok = _plex()
    meta = json.loads(_get(f"{base}/library/metadata/{key}", tok))["MediaContainer"]["Metadata"][0]
    # Épisode : l'affiche de la série (plus parlante que la vignette d'image).
    thumb = meta.get("grandparentThumb") or meta.get("parentThumb") or meta.get("thumb")
    q = parse.urlencode({"width": 240, "height": 360, "minSize": 1, "upscale": 1, "url": thumb})
    img = _get(f"{base}/photo/:/transcode?{q}", tok, "image/jpeg")
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = img
    return img


# Seule l'interface (servie en local par overlay.py) lit le relais : une page web quelconque
# ouverte sur la machine ne doit pas pouvoir lire la caméra, les captures ou les affiches.
UI_ORIGINS = ("http://127.0.0.1:8768", "http://localhost:8768")


def _resp(status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> Response:
    h = Headers({"Content-Type": ctype, "Content-Length": str(len(body)), "Access-Control-Allow-Origin": UI_ORIGINS[0],
                 "Cache-Control": "max-age=3600" if status < 400 else "no-store", **(extra or {})})
    return Response(status, HTTPStatus(status).phrase, h, body)


_QS = ("qs", "-p", "/usr/share/omarchy/shell", "ipc", "call", "flightline")
_fl: dict[str, Any] = {"open": False, "last": 0.0, "task": None}


async def _qs(*args: str) -> str:
    proc = await asyncio.create_subprocess_exec(*_QS, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    return out.decode().strip()


async def _flightline_closer() -> None:
    while True:
        await asyncio.sleep(2)
        if _fl["open"] and asyncio.get_running_loop().time() - _fl["last"] > 8:
            await _qs("close")
            _fl["open"] = False


async def _flightline_frame() -> bytes:
    loop = asyncio.get_running_loop()
    _fl["last"] = loop.time()
    if _fl["task"] is None:
        _fl["task"] = asyncio.ensure_future(_flightline_closer())
    if not _fl["open"]:
        await _qs("open")
        await _qs("home")
        _fl["open"] = True
        await asyncio.sleep(1.2)  # le globe se met en place
    path = await _qs("snapshot")
    await asyncio.sleep(0.35)     # le PNG arrive juste après l'appel
    return await asyncio.to_thread(lambda: open(path, "rb").read())


def _adsb(lat: str, lon: str, nm: str) -> bytes:
    url = f"https://api.adsb.lol/v2/point/{lat}/{lon}/{min(250, int(nm))}"
    with request.urlopen(request.Request(url, headers={"User-Agent": "jarvis-os"}), timeout=8) as r:
        return r.read()


DIAGRAMS = __import__("pathlib").Path.home() / ".local/share/jarvis/diagrams"
_DIAG = re.compile(r"^/diagram/([A-Za-z0-9._-]{1,80})$")
SHOTS = DIAGRAMS.parent / "shots"
_YT = re.compile(r"^/youtube/([A-Za-z0-9_-]{6,20})\.mp4$")
YT_CACHE = __import__("pathlib").Path.home() / ".cache/jarvis/youtube"


def _ranged(path: Any, req: Any) -> Response:
    """Fichier vidéo avec Range (le lecteur avance / recule à la souris)."""
    import mimetypes

    ext = path.suffix.lower()
    ctype = "video/mp4" if ext in (".mp4", ".mov", ".m4v") else (mimetypes.guess_type(str(path))[0] or "application/octet-stream")
    size = path.stat().st_size
    rng = re.match(r"bytes=(\d*)-(\d*)", req.headers.get("Range", "") or "")
    if not rng:
        return _resp(200, path.read_bytes(), ctype, {"Accept-Ranges": "bytes"})
    a = int(rng.group(1) or 0)
    b = min(int(rng.group(2)) if rng.group(2) else a + 4 * 2**20 - 1, size - 1)
    with path.open("rb") as fh:
        fh.seek(a)
        chunk = fh.read(b - a + 1)
    return _resp(206, chunk, ctype, {"Accept-Ranges": "bytes", "Content-Range": f"bytes {a}-{b}/{size}"})


_SHOT = re.compile(r"^/shot/([a-z0-9-]{1,40})\.png$")
_REVISION = re.compile(r"^/revision/img/([a-z0-9-]{1,40})\.png$")
_MEDIA = re.compile(r"^/media/([A-Za-z0-9_-]{8,32})\.[a-z0-9]{1,5}$")
# Les adresses fixes que ce relais sert (toutes en lecture : son serveur refuse tout corps de requête).
_FIXES = frozenset({"/lang", "/camera/live.jpg", "/satellite/etat.json", "/satellite/camera.jpg", "/monde/situation.json",
                    "/meteo/maison.json", "/flightline/frame"})


def route_lecture(chemin: str) -> bool:
    """Le chemin est-il une des lectures que ce relais sert ? La liste blanche du relais de la tablette (tablette.py) :
    un appareil appairé n'atteint rien d'autre du pont par HTTP."""
    return chemin in _FIXES or any(m.fullmatch(chemin) for m in (_DIAG, _REVISION, _YT, _MEDIA, _SHOT, _ADSB, _KEY))

# Diagramme Archify dans une fenêtre : sans barre d'outils ni panneaux, le SVG cadré entier ;
# Jarvis le pilote par postMessage (centrer sur une brique, zoom, flux, retour à la vue complète).
_EMBED = """<style id="jarvis-embed">
html,body{margin:0!important;padding:0!important;overflow:hidden!important;height:100%!important;background:#fff}
.toolbar,.header,.no-print,.diagram-guide,.node-finder,.focus-chip{display:none!important}
.container{max-width:none!important;width:100vw!important;height:100vh!important;padding:0!important;margin:0!important}
.container>*:not(.diagram-container){display:none!important}
.diagram-container{width:100vw!important;height:100vh!important;padding:0!important;margin:0!important;border:0!important;
  box-shadow:none!important;display:flex!important;align-items:center;justify-content:center}
.diagram-container svg{width:100%!important;height:100%!important;max-width:none!important;max-height:none!important}
</style>
<script>
window.addEventListener("message", function (ev) {
  var m = ev.data || {}, A = window.Archify || {};
  function call(path, arg) { try { var o = A; path.split(".").forEach(function (k) { o = o && o[k]; }); if (typeof o === "function") return o(arg); } catch (e) {} }
  function node(q) {
    q = String(q || "").toLowerCase();
    var all = Array.prototype.slice.call(document.querySelectorAll("[data-node-id]"));
    return all.find(function (g) { return g.dataset.nodeId.toLowerCase() === q; }) ||
           all.find(function (g) { return (g.dataset.nodeLabel || "").toLowerCase() === q; }) ||
           all.find(function (g) { return ((g.dataset.nodeLabel || "") + " " + g.dataset.nodeId).toLowerCase().indexOf(q) >= 0; });
  }
  if (m.cmd === "focus") { var g = node(m.node); if (g) { g.dispatchEvent(new MouseEvent("click", { bubbles: true })); call("view.zoomIn"); } }
  else if (m.cmd === "flow") { if (!call("radar.open")) call("routeProbe.toggle", { focusNode: true }); }
  else if (m.cmd === "zoom_in") call("view.zoomIn");
  else if (m.cmd === "zoom_out") call("view.zoomOut");
  else if (m.cmd === "reset") { call("focus.clear"); call("radar.close"); call("routeProbe.clear"); call("view.reset"); }
});
</script>"""


def _origine_admise(req: Any) -> bool:
    """L'interface locale (ou le relais de la tablette, qui la présente), ou un outil sans navigateur. Jamais un site
    étranger : avant le 17/11, seul l'en-tête CORS limitait la lecture, et une page web quelconque pouvait encore
    afficher les captures (balise img) ou lancer le flux Plex, dont l'adresse porte le jeton."""
    origine = req.headers.get("Origin")
    if origine is not None and origine not in UI_ORIGINS:
        return False
    return (req.headers.get("Sec-Fetch-Site") or "").lower() != "cross-site"


async def process_request(connection: Any, req: Any) -> Response | None:
    if (req.headers.get("Upgrade") or "").lower() != "websocket" and not _origine_admise(req):
        return _resp(403, b"", "text/plain")   # le WebSocket, lui, est filtré par `origins` du serveur
    dg = _DIAG.match(req.path.split("?")[0])
    if dg:
        f = DIAGRAMS / f"{dg.group(1).lower()}.html"
        if f.is_file():
            body = f.read_bytes()
            if "embed=1" in req.path:          # dans une fenêtre de l'interface : le schéma seul, pilotable
                body = body.replace(b"</head>", _EMBED.encode() + b"</head>", 1)
            return _resp(200, body, "text/html; charset=utf-8", {"Cache-Control": "no-store"})
        return _resp(404, b"pas de diagramme", "text/plain")
    rv = _REVISION.match(req.path.split("?")[0])
    if rv:
        from jarvis_core.modules.famille.ecole.school_tools import LESSONS

        f = LESSONS / "img" / f"{rv.group(1)}.png"
        return _resp(200, f.read_bytes(), "image/png") if f.is_file() else _resp(404, b"", "image/png")
    yt = _YT.match(req.path.split("?")[0])
    if yt:
        f = YT_CACHE / f"{yt.group(1)}.mp4"
        return _ranged(f, req) if f.is_file() else _resp(404, b"", "video/mp4")
    if req.path.split("?")[0] == "/lang":                # langue de Jarvis : l'interface se traduit en suivant
        from jarvis_core.socle.langue.lang import get as _lang

        return _resp(200, json.dumps({"lang": _lang()}).encode(), "application/json", {"Cache-Control": "no-store"})
    md = _MEDIA.match(req.path.split("?")[0])
    if md:                                  # fichier désigné par Jarvis (outil display), jamais un chemin libre
        from jarvis_core.modules.corps.interface.display_tools import media_path

        f = media_path(md.group(1))
        return _ranged(f, req) if f is not None and f.is_file() else _resp(404, b"", "text/plain")
    sh = _SHOT.match(req.path.split("?")[0])
    if sh and sh.group(1).startswith(("cam-", "face", "enr")):
        from jarvis_core.socle.securite.privacy import camera_masked

        if camera_masked():                   # masquage demandé : jamais une photo de personne, même demandée à la main
            return _resp(404, b"", "image/png")
    if sh:
        f = SHOTS / f"{sh.group(1)}.png"
        if f.is_file():
            return _resp(200, f.read_bytes(), "image/png", {"Cache-Control": "max-age=300"})
        return _resp(404, b"", "image/png")
    if req.path.split("?")[0] == "/camera/live.jpg":        # caméra en direct, objets encadrés
        from ..desktop import gestures_cam
        from jarvis_core.socle.securite.privacy import camera_masked

        if camera_masked():
            return _resp(404, b"", "image/jpeg")

        if gestures_cam.live_jpeg:
            return _resp(200, gestures_cam.live_jpeg, "image/jpeg", {"Cache-Control": "no-store"})
        return _resp(404, b"", "image/jpeg")
    if req.path.split("?")[0] == "/satellite/etat.json":     # fenêtre Satellite : état réel du Pi, relu à chaque appel
        from jarvis_core.modules.satellites.satellite_salon import satellite
        from jarvis_core.socle.securite.privacy import scrub_data

        vue = await asyncio.to_thread(satellite.lire)
        return _resp(200, json.dumps(scrub_data(vue), ensure_ascii=False).encode(), "application/json", {"Cache-Control": "no-store"})
    if req.path.split("?")[0] == "/satellite/camera.jpg":    # aperçu en direct de la caméra du salon (l'adresse reste ici)
        from jarvis_core.modules.satellites.satellite_salon import satellite
        from jarvis_core.socle.securite.privacy import camera_masked

        img = None if camera_masked() else await asyncio.to_thread(satellite.instantane)
        return _resp(200, img, "image/jpeg", {"Cache-Control": "no-store"}) if img else _resp(404, b"", "image/jpeg")
    if req.path.split("?")[0] == "/monde/situation.json":   # salle de situation : relue toutes les 30 s par le globe
        from jarvis_core.modules.monde.monde import monde_tools

        if not monde_tools.actif():
            return _resp(404, b"{}", "application/json")
        try:
            vue = await asyncio.to_thread(monde_tools.situation)
            return _resp(200, json.dumps(vue, ensure_ascii=False).encode(), "application/json", {"Cache-Control": "no-store"})
        except Exception as exc:  # noqa: BLE001
            logger.debug("uiproxy monde : %s", exc)
            return _resp(502, b"{}", "application/json")
    if req.path.split("?")[0] == "/meteo/maison.json":       # horloge de l'interface : la maison réglée, pas l'adresse IP
        from jarvis_core.modules.maison.meteo import weather_tools

        try:
            vue = await asyncio.to_thread(weather_tools.maintenant_maison)
        except Exception as exc:  # noqa: BLE001
            logger.debug("uiproxy météo : %s", exc)
            return _resp(502, b"{}", "application/json")
        if vue is None:
            return _resp(404, b"{}", "application/json")
        return _resp(200, json.dumps(vue, ensure_ascii=False).encode(), "application/json", {"Cache-Control": "no-store"})
    if req.path.split("?")[0] == "/flightline/frame":
        try:
            return _resp(200, await _flightline_frame(), "image/png", {"Cache-Control": "no-store"})
        except Exception as exc:  # noqa: BLE001
            logger.debug("uiproxy flightline : %s", exc)
            return _resp(502, b"", "image/png")
    a = _ADSB.match(req.path.split("?")[0])
    if a:
        try:
            return _resp(200, await asyncio.to_thread(_adsb, *a.groups()), "application/json", {"Cache-Control": "no-store"})
        except Exception as exc:  # noqa: BLE001
            logger.debug("uiproxy adsb : %s", exc)
            return _resp(502, b"{}", "application/json")
    m = _KEY.match(req.path.split("?")[0])
    if not m:
        return None  # connexion WebSocket normale
    what, key = m.groups()
    try:
        if what == "poster":
            img = await asyncio.to_thread(_poster, key)
            return _resp(200, img, "image/jpeg")
        from jarvis_core.modules.maison.cinema.plex import PlexAdapter

        px = PlexAdapter()
        items = [i for raw in (await px._fetch(f"/library/metadata/{key}")).get("Metadata", []) if (i := px._item(raw))]
        if not items:
            return _resp(404, b"introuvable", "text/plain")
        url = await px.hls_for(items[0])
        return _resp(302, b"", "text/plain", {"Location": url})
    except Exception as exc:  # noqa: BLE001
        logger.debug("uiproxy %s/%s : %s", what, key, exc)
        return _resp(502, b"plex indisponible", "text/plain")
