"""Bridge backend : un appel de capacité ``{cap, method, args}`` venu du shell.

  1. l'artefact existe ;
  2. la capacité exigée par l'appel est déclarée dans son meta.json (sinon refus) ;
  3. le handler s'exécute (délai maximal) ;
  4. l'appel est journalisé, accepté ou refusé.

Le shell fait déjà le contrôle 2 côté navigateur ; on le refait ici parce que
le navigateur ne fait pas foi.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from . import store
from .capabilities import Audit, CapabilityError, check, required
from .db import ArtifactDB

logger = logging.getLogger("jarvis.artifacts")

MAX_PROMPT = 8000
ASK_PER_HOUR = int(os.environ.get("JARVIS_ARTIFACT_ASK_PER_HOUR", "30"))
MAX_ASSET = 5 * 2**20
MAX_ASSETS_TOTAL = 100 * 2**20
# Pas de HTML, de SVG ni de JS : un asset ne doit jamais devenir une page exécutable.
ASSET_MIME = re.compile(r"^(image/(png|jpeg|gif|webp|avif)|audio/(mpeg|ogg|wav|webm)|video/(mp4|webm)"
                        r"|application/(pdf|json)|text/(plain|csv))$")
_NAME_RE = re.compile(r"[^A-Za-z0-9 ._()-]")
HANDLER_TIMEOUT = 120.0

AskFn = Callable[[str], Awaitable[str]]
DataFn = Callable[[str, Any], Awaitable[Any]]
ViewerFn = Callable[[], dict[str, Any]]


async def _default_ask(prompt: str) -> str:
    from .llm import ask_model, complete

    system = ("Tu réponds à une question posée depuis une petite application (artefact) de Jarvis. "
              "Réponds en texte brut, en français sauf si la question est dans une autre langue, sans préambule.")
    return await complete(prompt, system=system, model=ask_model(), timeout=90)


async def _default_data(source: str, query: Any) -> Any:
    from .data_sources import fetch

    return await fetch(source, query)


def _default_viewer() -> dict[str, Any]:
    try:
        from jarvis_core.socle.config.foyer import owner

        name = owner()
    except Exception:  # noqa: BLE001
        name = os.environ.get("USER", "")
    return {"id": "owner", "name": name, "role": "owner"}


@dataclass
class Bridge:
    audit: Audit
    base_url: str
    ask: AskFn = _default_ask
    data: DataFn = _default_data
    viewer: ViewerFn = _default_viewer
    _asks: dict[str, deque[float]] = field(default_factory=lambda: defaultdict(deque))

    async def call(self, artifact_id: str, payload: Any) -> dict[str, Any]:
        """Toujours un dict ``{"ok": True, "result": …}`` ou ``{"ok": False, "error": code, "message": …}``."""
        meta = store.load(artifact_id)
        if meta is None:
            return {"ok": False, "error": "not_found", "message": "artefact introuvable"}
        payload = payload if isinstance(payload, dict) else {}
        cap, method, args = payload.get("cap"), payload.get("method"), payload.get("args")
        args = args if isinstance(args, dict) else {}
        version = meta.get("current")
        try:
            need = required(cap, method, args)
        except CapabilityError as exc:
            self.audit.log(artifact_id=artifact_id, version=version, capability=str(cap)[:40], method=str(method)[:40],
                           allowed=False, error=exc.code)
            return {"ok": False, "error": exc.code, "message": str(exc)}
        try:
            check(meta, cap, method, args)
        except CapabilityError as exc:
            self.audit.log(artifact_id=artifact_id, version=version, capability=need, method=method,
                           allowed=False, error=exc.code)
            return {"ok": False, "error": exc.code, "message": str(exc)}

        t0 = time.monotonic()
        error: str | None = None
        try:
            result = await self._dispatch(artifact_id, cap, method, args)
            return {"ok": True, "result": result}
        except CapabilityError as exc:
            error = exc.code
            return {"ok": False, "error": exc.code, "message": str(exc)}
        except Exception as exc:  # noqa: BLE001
            error = "internal_error"
            logger.warning("artefact %s · %s.%s : %s", artifact_id, cap, method, type(exc).__name__)
            return {"ok": False, "error": "internal_error", "message": "erreur interne"}
        finally:
            self.audit.log(artifact_id=artifact_id, version=version, capability=need, method=method, allowed=True,
                           duration_ms=int((time.monotonic() - t0) * 1000), error=error)

    def log_denied(self, artifact_id: str, cap: Any, method: Any) -> None:
        """Refus prononcé par le shell (la requête n'a pas été relayée) : journal seulement."""
        if store.load(artifact_id) is None:
            return
        self.audit.log(artifact_id=artifact_id, version=None, capability=str(cap)[:40], method=str(method)[:40],
                       allowed=False, error="denied_by_shell")

    # ── handlers ─────────────────────────────────────────────────────────
    async def _dispatch(self, artifact_id: str, cap: str, method: str, args: dict[str, Any]) -> Any:
        import asyncio

        if cap == "db":
            db = ArtifactDB(store.artifact_dir(artifact_id) / "data.sqlite")
            c = args.get("collection")
            fn = {
                "get": lambda: db.get(c, args.get("id")),
                "set": lambda: db.set(c, args.get("id"), args.get("data")),
                "update": lambda: db.update(c, args.get("id"), args.get("data")),
                "delete": lambda: db.delete(c, args.get("id")),
                "list": lambda: db.list(c, args.get("options")),
                "query": lambda: db.query(c, args.get("query")),
            }[method]
            return await asyncio.to_thread(fn)
        if cap == "ask":
            prompt = args.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise CapabilityError("bad_request", "prompt vide")
            if len(prompt) > MAX_PROMPT:
                raise CapabilityError("too_large", f"prompt trop long ({MAX_PROMPT} caractères max)")
            self._rate_limit(artifact_id)
            text = await asyncio.wait_for(self.ask(prompt), HANDLER_TIMEOUT)
            return {"text": text}
        if cap == "data":
            return await asyncio.wait_for(self.data(args["source"], args.get("query")), HANDLER_TIMEOUT)
        if cap == "viewer":
            return self.viewer()
        if cap == "assets":
            return await asyncio.to_thread(self._assets, artifact_id, method, args)
        raise CapabilityError("unknown_capability")

    def _rate_limit(self, artifact_id: str) -> None:
        q, t = self._asks[artifact_id], time.monotonic()
        while q and t - q[0] > 3600:
            q.popleft()
        if len(q) >= ASK_PER_HOUR:
            raise CapabilityError("rate_limited", f"{ASK_PER_HOUR} questions par heure au plus")
        q.append(t)

    def asset_url(self, artifact_id: str, asset_id: str) -> str:
        return f"{self.base_url}/assets/{artifact_id}/{asset_id}"

    def _assets(self, artifact_id: str, method: str, args: dict[str, Any]) -> Any:
        d = store.artifact_dir(artifact_id)
        db = ArtifactDB(d / "data.sqlite")
        if method == "list":
            return [{**a, "url": self.asset_url(artifact_id, a["id"])} for a in db.asset_list()]
        if method == "url":
            aid = args.get("id")
            if not isinstance(aid, str) or not re.fullmatch(r"[0-9a-f]{64}", aid) or db.asset_get(aid) is None:
                raise CapabilityError("not_found", "asset introuvable")
            return self.asset_url(artifact_id, aid)
        # upload
        mime, b64 = args.get("type"), args.get("data")
        name = _NAME_RE.sub("_", str(args.get("name") or "fichier"))[:120]
        if not isinstance(mime, str) or not ASSET_MIME.match(mime):
            raise CapabilityError("bad_request", "type de fichier refusé")
        if not isinstance(b64, str) or len(b64) > MAX_ASSET * 4 // 3 + 8:
            raise CapabilityError("too_large", "fichier trop gros (5 Mo max)")
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise CapabilityError("bad_request", "données base64 invalides") from None
        if len(raw) > MAX_ASSET:
            raise CapabilityError("too_large", "fichier trop gros (5 Mo max)")
        folder = d / "assets"
        folder.mkdir(exist_ok=True)
        used = sum(f.stat().st_size for f in folder.iterdir() if f.is_file())
        if used + len(raw) > MAX_ASSETS_TOTAL:
            raise CapabilityError("quota_exceeded", "espace des fichiers plein (100 Mo)")
        aid = hashlib.sha256(raw).hexdigest()
        f = folder / aid
        if not f.exists():
            tmp = folder / f".{aid}.tmp"
            tmp.write_bytes(raw)
            os.replace(tmp, f)
        row = db.asset_add(aid, name, mime, len(raw))
        return {**row, "url": self.asset_url(artifact_id, aid)}
