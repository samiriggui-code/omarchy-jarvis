"""Serveur HTTP local des artefacts (stdlib), 127.0.0.1 seulement.

  GET  /                          liste des artefacts
  GET  /a/<id>                    shell (page de confiance) → iframe sandbox
  GET  /raw/<id>/v<n>             HTML de l'artefact + SDK, CSP sandbox, sans réseau
  GET  /cadre/<id>/v<n>           le même, pour le panneau de l'interface (artefacts écrits par Jarvis : CSP stricte, sans SDK)
  GET  /assets/<id>/<sha256>      fichier envoyé par jarvis.assets.upload
  POST /api/<id>/call             appel de capacité relayé par le shell
  POST /api/<id>/denied           refus prononcé par le shell (journal)
  POST /api/artifacts             génération  {"prompt": "..."}             (jeton admin)
  POST /api/artifacts/<id>/edit   modification {"prompt": "..."}            (jeton admin)

Protection de l'API :
  - Host dans la liste attendue (contre le DNS rebinding) ;
  - /call et /denied : Origin = celle du shell, et jeton HMAC propre à l'artefact,
    écrit dans la page shell (une autre page web ne peut pas le lire) ;
  - génération : jeton admin lu dans <racine>/.admin_token (0600), pour les
    outils locaux (CLI, cerveau), jamais pour une page.

Variables : JARVIS_ARTIFACTS_PORT (8769), JARVIS_ARTIFACTS_HOST (jarvis.localhost).
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from . import store
from .bridge import Bridge
from .capabilities import Audit
from .shell import CSP_STRICTE, artifact_csp, cadre_csp, inject_sdk, render_cadre, render_shell, shell_csp

logger = logging.getLogger("jarvis.artifacts.server")

MAX_BODY = 8 * 2**20
_ID = r"([a-z0-9]{6,32})"
R_SHELL = re.compile(rf"^/a/{_ID}/?$")
R_RAW = re.compile(rf"^/raw/{_ID}/v(\d{{1,6}})$")
R_CADRE = re.compile(rf"^/cadre/{_ID}/v(\d{{1,6}})$")
R_ASSET = re.compile(rf"^/assets/{_ID}/([0-9a-f]{{64}})$")
R_API = re.compile(rf"^/api/{_ID}/(call|denied)$")
R_EDIT = re.compile(rf"^/api/artifacts/{_ID}/edit$")


def port() -> int:
    return int(os.environ.get("JARVIS_ARTIFACTS_PORT", "8769"))


def public_host() -> str:
    return os.environ.get("JARVIS_ARTIFACTS_HOST", "jarvis.localhost").strip() or "jarvis.localhost"


def base_url() -> str:
    return f"http://{public_host()}:{port()}"


def shell_url(artifact_id: str) -> str:
    return f"{base_url()}/a/{artifact_id}"


def cadre_url(artifact_id: str, version: int) -> str:
    return f"{base_url()}/cadre/{artifact_id}/v{int(version)}"


def interfaces() -> list[str]:
    """Les origines de l'interface, seules admises autour d'un artefact (JARVIS_INTERFACE_ORIGINES pour les essais)."""
    env = os.environ.get("JARVIS_INTERFACE_ORIGINES", "").split()
    return env or ["http://127.0.0.1:8768", "http://localhost:8768"]


def admin_token() -> str:
    f = store.root() / ".admin_token"
    if not f.is_file():
        store.root().mkdir(parents=True, exist_ok=True)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_urlsafe(32))
    return f.read_text().strip()


class App:
    def __init__(self, bridge: Bridge | None = None, *, generator: Any = None) -> None:
        self.secret = secrets.token_bytes(32)
        self.hosts = {f"{h}:{port()}" for h in (public_host(), "127.0.0.1", "localhost")}
        self.origins = sorted(f"http://{h}" for h in self.hosts)
        self.bridge = bridge or Bridge(audit=Audit(store.root() / "_audit.sqlite"), base_url=base_url())
        self.generator = generator
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="artifacts-loop", daemon=True).start()

    def token(self, artifact_id: str) -> str:
        return hmac.new(self.secret, artifact_id.encode(), hashlib.sha256).hexdigest()

    def run(self, coro: Any, timeout: float = 600) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


class Handler(BaseHTTPRequestHandler):
    server_version = "jarvis"
    sys_version = ""
    app: App

    def log_message(self, fmt: str, *args: Any) -> None:  # pas de chemins ni de requêtes dans le journal système
        pass

    # ── réponses ──────────────────────────────────────────────────────────
    def _send(self, status: int, body: bytes, ctype: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(status)
        base = {"Content-Type": ctype, "Content-Length": str(len(body)), "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}
        for k, v in {**base, **(headers or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj: Any) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _text(self, status: int, msg: str) -> None:
        self._send(status, msg.encode(), "text/plain; charset=utf-8")

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "") in self.app.hosts

    def _origin(self) -> str:
        return f"http://{self.headers.get('Host')}"

    def _body(self) -> Any:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            raise ValueError("taille")
        if not (self.headers.get("Content-Type") or "").startswith("application/json"):
            raise ValueError("type")
        return json.loads(self.rfile.read(n))

    # ── GET ───────────────────────────────────────────────────────────────
    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._text(421, "hôte refusé")
        path = self.path.split("?", 1)[0]
        try:
            if path == "/":
                return self._index()
            if m := R_SHELL.match(path):
                return self._shell(m.group(1))
            if m := R_RAW.match(path):
                return self._raw(m.group(1), int(m.group(2)))
            if m := R_CADRE.match(path):
                return self._cadre(m.group(1), int(m.group(2)))
            if m := R_ASSET.match(path):
                return self._asset(*m.groups())
        except store.StoreError:
            return self._text(404, "introuvable")
        return self._text(404, "introuvable")

    def _index(self) -> None:
        import html as h

        rows = "".join(
            f'<li><a href="/a/{a["id"]}">{h.escape(a.get("title") or a["id"])}</a> '
            f'<small>v{a.get("current")} · {h.escape(", ".join(a.get("capabilities") or []) or "aucune capacité")}</small></li>'
            for a in store.list_all())
        body = ("<!doctype html><meta charset=utf-8><title>Artefacts Jarvis</title>"
                "<style>body{font:15px system-ui;margin:2rem;background:#0b0d10;color:#e8e8e8}a{color:#7cc4ff}"
                "small{color:#999}</style><h1>Artefacts Jarvis</h1><ul>" + (rows or "<li>aucun</li>") + "</ul>")
        self._send(200, body.encode(), "text/html; charset=utf-8",
                   {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"})

    def _shell(self, artifact_id: str) -> None:
        meta = store.load(artifact_id)
        if meta is None:
            return self._text(404, "introuvable")
        nonce = secrets.token_urlsafe(16)
        page = render_shell(meta, src=f"/raw/{artifact_id}/v{meta['current']}", api=f"/api/{artifact_id}",
                            token=self.app.token(artifact_id), nonce=nonce)
        self._send(200, page.encode(), "text/html; charset=utf-8",
                   {"Content-Security-Policy": shell_csp(nonce), "X-Frame-Options": "DENY"})

    def _cadre(self, artifact_id: str, version: int) -> None:
        meta = store.load(artifact_id)
        if meta is None or meta.get("profil") != "strict":     # les anciens, plus permissifs, gardent leur fenêtre à part
            return self._text(404, "introuvable")
        store.html(artifact_id, version)
        self._send(200, render_cadre(meta, version).encode(), "text/html; charset=utf-8",
                   {"Content-Security-Policy": cadre_csp(self._origin(), artifact_id, version, interfaces())})

    def _raw(self, artifact_id: str, version: int) -> None:
        meta = store.load(artifact_id)
        if meta is None:
            return self._text(404, "introuvable")
        if meta.get("profil") == "strict":
            return self._send(200, store.html(artifact_id, version).encode(), "text/html; charset=utf-8", {"Content-Security-Policy": CSP_STRICTE})
        page = inject_sdk(store.html(artifact_id, version), self._origin())
        self._send(200, page.encode(), "text/html; charset=utf-8",
                   {"Content-Security-Policy": artifact_csp(self.app.origins)})

    def _asset(self, artifact_id: str, asset_id: str) -> None:
        from .db import ArtifactDB

        meta = store.load(artifact_id)
        if meta is None or "assets" not in (meta.get("capabilities") or []):
            return self._text(404, "introuvable")
        d = store.artifact_dir(artifact_id)
        row = ArtifactDB(d / "data.sqlite").asset_get(asset_id)
        f = d / "assets" / asset_id
        if row is None or not f.is_file():
            return self._text(404, "introuvable")
        self._send(200, f.read_bytes(), row["mime"],
                   {"Content-Security-Policy": "sandbox; default-src 'none'", "Cache-Control": "private, max-age=3600",
                    "Cross-Origin-Resource-Policy": "cross-origin"})

    # ── POST ──────────────────────────────────────────────────────────────
    def do_POST(self) -> None:
        if not self._host_ok():
            return self._text(421, "hôte refusé")
        path = self.path.split("?", 1)[0]
        if m := R_API.match(path):
            return self._api(*m.groups())
        if path == "/api/artifacts" or R_EDIT.match(path):
            return self._generate(path)
        return self._text(404, "introuvable")

    def _api(self, artifact_id: str, action: str) -> None:
        # Seul le shell de CET artefact : même origine que lui, et son jeton.
        if self.headers.get("Origin") != self._origin():
            return self._json(403, {"ok": False, "error": "forbidden", "message": "origine refusée"})
        token = self.headers.get("X-Jarvis-Token") or ""
        if not hmac.compare_digest(token, self.app.token(artifact_id)):
            return self._json(403, {"ok": False, "error": "forbidden", "message": "jeton refusé"})
        try:
            payload = self._body()
        except (ValueError, json.JSONDecodeError):
            return self._json(400, {"ok": False, "error": "bad_request", "message": "requête invalide"})
        if action == "denied":
            self.app.bridge.log_denied(artifact_id, (payload or {}).get("cap"), (payload or {}).get("method"))
            return self._json(200, {"ok": True})
        res = self.app.run(self.app.bridge.call(artifact_id, payload), timeout=200)
        self._json(200, res)

    def _generate(self, path: str) -> None:
        if self.headers.get("Origin"):                       # un navigateur : jamais
            return self._json(403, {"ok": False, "error": "forbidden"})
        if not hmac.compare_digest(self.headers.get("X-Jarvis-Admin") or "", admin_token()):
            return self._json(403, {"ok": False, "error": "forbidden"})
        try:
            body = self._body()
            prompt = body.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("prompt")
        except (ValueError, AttributeError, json.JSONDecodeError):
            return self._json(400, {"ok": False, "error": "bad_request"})
        from . import generate

        gen = self.app.generator or generate
        try:
            if path == "/api/artifacts":
                res = self.app.run(gen.new(prompt))
            else:
                res = self.app.run(gen.edit(R_EDIT.match(path).group(1), prompt))  # type: ignore[union-attr]
        except generate.GenerationError as exc:
            return self._json(422, {"ok": False, "error": "generation_failed", "message": str(exc)})
        except store.StoreError as exc:
            return self._json(404, {"ok": False, "error": "not_found", "message": str(exc)})
        self._json(200, {"ok": True, **res, "url": shell_url(res["id"])})


def make_server(app: App | None = None, *, bind: str = "127.0.0.1", port_: int | None = None) -> ThreadingHTTPServer:
    app = app or App()
    handler = type("BoundHandler", (Handler,), {"app": app})
    srv = ThreadingHTTPServer((bind, port() if port_ is None else port_), handler)
    srv.daemon_threads = True
    return srv


def serve() -> None:
    srv = make_server()
    logger.info("artefacts · %s", base_url())
    print(f"artefacts · {base_url()}", flush=True)
    try:
        srv.serve_forever()
    finally:
        srv.server_close()
