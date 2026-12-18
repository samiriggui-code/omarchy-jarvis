"""Ingest HTTP des utterances du satellite salon (Pi → Core).

Symétrique de `salon_speaker` : le Pi n'ouvre pas de WebSocket. Il POST un WAV
après détection de parole ; le Core transcrit puis enchaîne `handle_user_chat`.
La réponse parlée repart déjà vers le jack via `salon_speaker`.

Écoute loopback (`127.0.0.1:8766`) — nginx proxifie `/v1/salon/` et
`/v1/devices/` depuis le LAN.

Passerelle des sessions Claude : `/v1/gateway/*` délègue à `salon_gateway` (jeton toujours exigé).

Le téléphone du propriétaire : `/v1/telephone*` délègue à `telephone` ; pas de jeton du salon, l'appareil est
identifié par Tailscale (seuls les appareils autorisés du réseau privé entrent).

Routines programmées : `POST /v1/routines/declencher {id}` (le minuteur systemd d'une routine, `brain/routines.py`) ;
en local seulement (127.0.0.1, sans en-tête de relais), jeton du salon s'il est réglé.

Phase Device 0 : les routes `/v1/devices/*` délèguent à `DeviceRegistry`
(lecture / annonce, pas d'action).
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
import os
import re
import socketserver
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Awaitable, Callable

if TYPE_CHECKING:
    from jarvis_core.modules.satellites.registre.devices import DeviceRegistry

logger = logging.getLogger("jarvis.salon_ingest")

DEFAULT_HOST = os.environ.get("JARVIS_SALON_INGEST_HOST", "127.0.0.1")
DEFAULT_PORT = int(os.environ.get("JARVIS_SALON_INGEST_PORT", "8766"))

UtteranceHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
# (méthode, chemin, client, corps) → (code HTTP, réponse) — voir `salon_gateway`.
GatewayHandler = Callable[[str, str, str, dict[str, Any]], Awaitable[tuple[int, dict[str, Any]]]]
# (texte tapé sur le téléphone) → réponse en texte — voir `telephone`.
TelephoneTour = Callable[[str], Awaitable[str]]


def salon_token() -> str:
    return (os.environ.get("JARVIS_SALON_TOKEN") or "").strip()


def jeton_valide(authorization: str, en_tete_salon: str = "") -> bool:
    """Le jeton du salon, comparé à temps constant. Sans jeton réglé, REFUS (17/11 : avant, « sans jeton = ouvert »)."""
    attendu = salon_token().encode()
    if not attendu:
        return False
    porteur = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
    return any(hmac.compare_digest(d.encode(), attendu) for d in (porteur, en_tete_salon.strip()))


class _Handler(BaseHTTPRequestHandler):
    loop: asyncio.AbstractEventLoop | None = None
    on_utterance: UtteranceHandler | None = None
    devices: DeviceRegistry | None = None
    gateway: GatewayHandler | None = None
    telephone: TelephoneTour | None = None

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self) -> bool:
        return jeton_valide(self.headers.get("Authorization") or "", self.headers.get("X-Jarvis-Salon-Token") or "")

    def _refuser(self) -> None:
        """403 quand aucun jeton n'est réglé (tout est fermé), 401 pour un jeton absent ou faux."""
        if not salon_token():
            self._json(403, {"ok": False, "error": "fermé : JARVIS_SALON_TOKEN absent"})
        else:
            self._json(401, {"ok": False, "error": "unauthorized"})

    def _gateway(self, method: str, path: str, data: dict[str, Any]) -> None:
        """Passerelle des sessions Claude : jeton exigé même en local (pas de « sans jeton = ouvert »)."""
        if not salon_token():
            self._json(403, {"ok": False, "error": "passerelle fermée : JARVIS_SALON_TOKEN absent"})
            return
        if self.loop is None or self.gateway is None:
            self._json(503, {"ok": False, "error": "gateway not ready"})
            return
        client = self.headers.get("X-Jarvis-Client") or ""
        fut = asyncio.run_coroutine_threadsafe(self.gateway(method, path, client, data), self.loop)
        try:
            code, result = fut.result(timeout=30)
        except Exception as exc:  # noqa: BLE001
            logger.exception("passerelle %s échouée", path)
            self._json(500, {"ok": False, "error": str(exc)[:200]})
            return
        self._json(code, result)

    def _telephone(self, method: str, path: str, data: dict[str, Any]) -> None:
        """Le téléphone du propriétaire, par le réseau privé : identifié par Tailscale, jamais par le jeton du salon."""
        from jarvis_core.modules.satellites.android import telephone

        if self.loop is None:
            self._json(503, {"ok": False, "error": "ingest not ready"})
            return
        fut = asyncio.run_coroutine_threadsafe(
            telephone.traiter(method, path, self.client_address[0], data, self.telephone,
                              requete=self.path.split("?", 1)[1] if "?" in self.path else "",
                              entetes={k.title(): v for k, v in self.headers.items()}), self.loop)
        try:
            code, ctype, raw = fut.result(timeout=telephone.ATTENTE_S + 15)
        except Exception as exc:  # noqa: BLE001
            logger.exception("téléphone %s échoué", path)
            self._json(500, {"ok": False, "error": str(exc)[:200]})
            return
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any] | None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if not body:
            return {}
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path.rstrip("/") in ("/health", "/v1/salon/health"):
            self._json(200, {"ok": True, "role": "salon-ingest"})
            return
        if path.startswith("/v1/telephone"):
            self._telephone("GET", path, {})
            return
        # Ouvert sur le LAN (plus de nginx devant) : tout le reste exige le jeton,
        # sauf la vérification caméra qui porte son propre jeton signé.
        if path != "/v1/salon/camera/verify" and not self._authorized():
            self._refuser()
            return
        if path.startswith("/v1/devices"):
            if self.devices is None:
                self._json(503, {"ok": False, "error": "devices not ready"})
                return
            result = self.devices.handle_http("GET", path, None)
            code = 200 if result.get("ok", True) else (404 if result.get("error") == "not found" else 400)
            self._json(code, result)
            return
        if path.startswith("/v1/gateway/"):
            self._gateway("GET", path.rstrip("/"), {})
            return
        if path.startswith("/v1/memory"):
            self._json(405, {"ok": False, "error": "POST requis"})
            return
        if path == "/v1/salon/camera/verify":
            from jarvis_core.modules.corps.vision.camera_access import verify_camera_token

            qs = self.path.split("?", 1)[1] if "?" in self.path else ""
            params = {
                k: v
                for k, v in (p.split("=", 1) for p in qs.split("&") if "=" in p)
            }
            # nginx auth_request : la sous-requête interne n'a pas les query
            # args du client (`$arg_*` y est vide — sous-requête vers une URI
            # sans query string). $request_uri, lui, reflète toujours la
            # requête originale complète — nginx le forwarde en header.
            original_uri = self.headers.get("X-Original-Uri") or ""
            device_id = params.get("device_id", "")
            token = params.get("t", "")
            if original_uri and "?" in original_uri:
                oqs = original_uri.split("?", 1)[1]
                oparams = {
                    k: v
                    for k, v in (p.split("=", 1) for p in oqs.split("&") if "=" in p)
                }
                device_id = device_id or oparams.get("device_id", "")
                token = token or oparams.get("t", "")
            if device_id and verify_camera_token(device_id, token):
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
            return
        if path.rstrip("/") in ("/v1/tool-events", "/v1/tool-events.json"):
            from jarvis_core.tool_events import fetch_recent_timeline

            limit = 50
            if "?" in self.path:
                qs = self.path.split("?", 1)[1]
                for part in qs.split("&"):
                    if part.startswith("limit="):
                        try:
                            limit = int(part.split("=", 1)[1])
                        except ValueError:
                            pass
            self._json(200, {"ok": True, "events": fetch_recent_timeline(limit)})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.startswith("/v1/telephone"):
            data = self._read_json_body()
            if data is None:
                self._json(400, {"ok": False, "error": "json invalide"})
                return
            self._telephone("POST", self.path.split("?", 1)[0], data)
            return
        path = self.path.split("?", 1)[0]
        routine = path.rstrip("/") == "/v1/routines/declencher"   # en local seulement ; jeton s'il est réglé (inchangé)
        if not self._authorized() and not (routine and not salon_token()):
            self._refuser()
            return

        if path.startswith("/v1/devices"):
            if self.devices is None:
                self._json(503, {"ok": False, "error": "devices not ready"})
                return
            data = self._read_json_body()
            if data is None:
                self._json(400, {"ok": False, "error": "json invalide"})
                return
            result = self.devices.handle_http("POST", path, data)
            if result.get("ok"):                # d'où le satellite s'annonce : son adresse, sans rien écrire en dur
                from jarvis_core.modules.satellites.satellite_salon.satellite import noter_annonce

                ip = self.client_address[0]
                if ip.startswith("127.") or ip == "::1":   # derrière nginx : l'adresse réelle est dans l'en-tête
                    ip = (self.headers.get("X-Real-IP") or (self.headers.get("X-Forwarded-For") or "").split(",")[0]).strip()
                noter_annonce(str(data.get("device_id") or ""), ip)
            code = 200 if result.get("ok") else 400
            self._json(code, result)
            return

        if path.startswith("/v1/gateway/"):
            data = self._read_json_body()
            if data is None:
                self._json(400, {"ok": False, "error": "json invalide"})
                return
            self._gateway("POST", path.rstrip("/"), data)
            return

        if path.rstrip("/") in ("/v1/events", "/v1/events.json"):   # un module hors du Core signale un évènement (§5.2)
            if not salon_token():           # faire parler Jarvis : jeton exigé même en local, comme la passerelle
                self._json(403, {"ok": False, "error": "évènements fermés : JARVIS_SALON_TOKEN absent"})
                return
            data = self._read_json_body()
            if data is None:
                self._json(400, {"ok": False, "error": "json invalide"})
                return
            from jarvis_core.brain.evenements import http as evenements_http

            code, result = evenements_http(data)
            self._json(code, result)
            return

        if path.rstrip("/") == "/v1/routines/declencher":   # le minuteur systemd d'une routine (brain/routines.py)
            ip = self.client_address[0]
            if not (ip.startswith("127.") or ip == "::1") or self.headers.get("X-Forwarded-For") or self.headers.get("X-Real-IP"):
                self._json(403, {"ok": False, "error": "routines : en local seulement"})
                return
            data = self._read_json_body()
            rid = str((data or {}).get("id") or "")
            if not re.fullmatch(r"r\d{6}-[0-9a-f]{4}", rid):
                self._json(400, {"ok": False, "error": "identifiant de routine invalide"})
                return
            if self.loop is None:
                self._json(503, {"ok": False, "error": "Core pas prêt"})
                return
            from jarvis_core.brain import routines

            asyncio.run_coroutine_threadsafe(routines.declencher(rid), self.loop)   # elle peut attendre (crochet)
            self._json(202, {"ok": True, "id": rid})
            return

        if path.startswith("/v1/memory"):
            data = self._read_json_body()
            if data is None:
                self._json(400, {"ok": False, "error": "json invalide"})
                return
            from jarvis_core.memory.http import handle_http

            result = handle_http("POST", path, data)
            code = 200 if result.get("ok") else (404 if result.get("error") == "not found" else 400)
            self._json(code, result)
            return

        path_norm = path.rstrip("/")
        if path_norm not in ("/v1/salon/utterance", "/v1/salon/utterance.json"):
            self._json(404, {"ok": False, "error": "not found"})
            return
        if self.loop is None or self.on_utterance is None:
            self._json(503, {"ok": False, "error": "ingest not ready"})
            return

        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            self._json(400, {"ok": False, "error": "json invalide"})
            return
        if not isinstance(data, dict):
            data = {}

        b64 = data.get("audio_b64") or ""
        if not b64 and body and self.headers.get("Content-Type", "").startswith("audio/"):
            b64 = base64.b64encode(body).decode("ascii")
            data = {
                "audio_b64": b64,
                "filename": data.get("filename") or "salon.wav",
            }

        fut = asyncio.run_coroutine_threadsafe(self.on_utterance(data), self.loop)
        try:
            result = fut.result(timeout=90)
        except Exception as exc:  # noqa: BLE001
            logger.exception("utterance salon échouée")
            self._json(500, {"ok": False, "error": str(exc)})
            return
        self._json(200, result if isinstance(result, dict) else {"ok": True})


class _Server(ThreadingHTTPServer):
    """ThreadingHTTPServer sans `socket.getfqdn` : sur 0.0.0.0, cette recherche DNS inverse attend son délai (5 s mesurées
    le 13/10) et retardait d'autant « Jarvis bureau prêt ». `server_name` n'est lu par aucun gestionnaire du Core."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = port


def start_salon_ingest(
    loop: asyncio.AbstractEventLoop,
    on_utterance: UtteranceHandler,
    *,
    devices: DeviceRegistry | None = None,
    gateway: GatewayHandler | None = None,
    telephone: TelephoneTour | None = None,
    host: str | None = None,
    port: int | None = None,
) -> ThreadingHTTPServer:
    """Démarre le serveur HTTP dans un thread daemon. Retourne le serveur."""
    _Handler.loop = loop
    _Handler.on_utterance = on_utterance
    _Handler.devices = devices
    _Handler.gateway = staticmethod(gateway) if gateway is not None else None  # sinon lié comme méthode
    _Handler.telephone = staticmethod(telephone) if telephone is not None else None
    bind_host = host if host is not None else DEFAULT_HOST
    bind_port = port if port is not None else DEFAULT_PORT
    if bind_host not in ("127.0.0.1", "localhost", "::1") and not salon_token():
        # Sans jeton, le LAN entier pourrait parler au cerveau : on reste en local.
        logger.warning("salon ingest · JARVIS_SALON_TOKEN absent → écoute locale seulement")
        bind_host = "127.0.0.1"
    server = _Server((bind_host, bind_port), _Handler)
    thread = threading.Thread(target=server.serve_forever, name="salon-ingest", daemon=True)
    thread.start()
    logger.info(
        "salon ingest · http://%s:%s/v1/salon/ · devices=%s",
        bind_host,
        bind_port,
        "on" if devices is not None else "off",
    )
    return server
