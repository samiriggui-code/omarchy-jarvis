"""Stockage des artefacts : un dossier par artefact, une version par publication.

  <racine>/<id>/meta.json
  <racine>/<id>/versions/v<n>/index.html
  <racine>/<id>/data.sqlite        (db.py)
  <racine>/<id>/assets/<sha256>    (bridge.py)

Racine : ``JARVIS_ARTIFACTS_DIR``, sinon ``~/.local/share/jarvis/artifacts``.
L'URL d'un artefact reste stable : elle sert toujours ``meta["current"]``.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .capabilities import normalize_capabilities

ID_RE = re.compile(r"^[a-z0-9]{6,32}$")
MAX_HTML = 2 * 2**20          # 2 Mo par version
_lock = threading.Lock()


class StoreError(ValueError):
    pass


def root() -> Path:
    env = os.environ.get("JARVIS_ARTIFACTS_DIR", "").strip()
    return Path(env) if env else Path.home() / ".local/share/jarvis/artifacts"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_id(artifact_id: str) -> str:
    if not isinstance(artifact_id, str) or not ID_RE.match(artifact_id):
        raise StoreError("identifiant d'artefact invalide")
    return artifact_id


def artifact_dir(artifact_id: str) -> Path:
    return root() / check_id(artifact_id)


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _write_meta(d: Path, meta: dict[str, Any]) -> None:
    _write_atomic(d / "meta.json", json.dumps(meta, ensure_ascii=False, indent=1).encode())


def load(artifact_id: str) -> dict[str, Any] | None:
    f = artifact_dir(artifact_id) / "meta.json"
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding="utf-8"))


def _check_html(html: str) -> bytes:
    if not isinstance(html, str) or not html.strip():
        raise StoreError("HTML vide")
    data = html.encode("utf-8")
    if len(data) > MAX_HTML:
        raise StoreError("HTML trop gros (2 Mo max)")
    return data


def create(*, title: str, description: str, capabilities: list[str], html: str, prompt: str = "", profil: str = "") -> dict[str, Any]:
    data = _check_html(html)
    caps = normalize_capabilities(capabilities)
    with _lock:
        root().mkdir(parents=True, exist_ok=True)
        while True:
            artifact_id = secrets.token_hex(5)          # 10 caractères [0-9a-f]
            d = root() / artifact_id
            try:
                d.mkdir()
                break
            except FileExistsError:
                continue
        (d / "versions" / "v1").mkdir(parents=True)
        _write_atomic(d / "versions" / "v1" / "index.html", data)
        ts = now()
        meta = {
            "id": artifact_id, "title": (title or "Sans titre").strip()[:120],
            "description": (description or "").strip()[:500], "capabilities": caps,
            "created_at": ts, "updated_at": ts, "current": 1,
            **({"profil": profil} if profil else {}),
            "versions": [{"n": 1, "at": ts, "prompt": prompt[:2000], "capabilities": caps}],
        }
        _write_meta(d, meta)
    return meta


def publish(artifact_id: str, html: str, *, capabilities: list[str] | None = None, prompt: str = "",
            title: str | None = None, description: str | None = None) -> dict[str, Any]:
    """Nouvelle version v<n+1> ; les capacités déclarées deviennent celles de la nouvelle version."""
    data = _check_html(html)
    with _lock:
        meta = load(artifact_id)
        if meta is None:
            raise StoreError("artefact introuvable")
        d = artifact_dir(artifact_id)
        n = int(meta["current"]) + 1
        while (d / "versions" / f"v{n}").exists():      # jamais réécrire une version publiée
            n += 1
        (d / "versions" / f"v{n}").mkdir(parents=True)
        _write_atomic(d / "versions" / f"v{n}" / "index.html", data)
        caps = normalize_capabilities(capabilities if capabilities is not None else meta["capabilities"])
        ts = now()
        meta.update(current=n, updated_at=ts, capabilities=caps)
        if title:
            meta["title"] = title.strip()[:120]
        if description is not None:
            meta["description"] = description.strip()[:500]
        meta.setdefault("versions", []).append({"n": n, "at": ts, "prompt": prompt[:2000], "capabilities": caps})
        _write_meta(d, meta)
    return meta


def html(artifact_id: str, version: int | None = None) -> str:
    meta = load(artifact_id)
    if meta is None:
        raise StoreError("artefact introuvable")
    n = int(version or meta["current"])
    f = artifact_dir(artifact_id) / "versions" / f"v{n}" / "index.html"
    if not f.is_file():
        raise StoreError("version introuvable")
    return f.read_text(encoding="utf-8")


def list_all() -> list[dict[str, Any]]:
    out = []
    if not root().is_dir():
        return out
    for d in root().iterdir():
        if d.is_dir() and ID_RE.match(d.name) and (d / "meta.json").is_file():
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            out.append({k: m.get(k) for k in ("id", "title", "description", "capabilities", "current", "updated_at")})
    return sorted(out, key=lambda m: m.get("updated_at") or "", reverse=True)
