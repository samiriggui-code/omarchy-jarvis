"""``jarvis.db`` : une base SQLite par artefact (``<id>/data.sqlite``), stdlib seule.

Documents JSON rangés par collection. ``query`` traduit un petit langage de
filtres en ``json_extract`` avec paramètres liés : aucun fragment SQL ne vient
de la page.

    where    {"done": false, "score": {"$gte": 3}, "tag": {"$in": ["a", "b"]}}
    order_by "score" | "-score" | "updated_at" | "-created_at" | "id"
    limit    1..500 (défaut 100)
"""
from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .capabilities import CapabilityError
from .store import now

COLLECTION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DOC_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
FIELD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}(\.[A-Za-z_][A-Za-z0-9_]{0,63}){0,7}$")
MAX_DOC = 2**20                  # 1 Mo par document
MAX_DOCS = 10_000                # par collection
MAX_DB = 50 * 2**20              # 50 Mo par base
MAX_LIMIT = 500

_OPS = {"$eq": "=", "$ne": "!=", "$gt": ">", "$gte": ">=", "$lt": "<", "$lte": "<=", "$like": "LIKE"}
_META_COLS = {"id", "created_at", "updated_at"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
  collection TEXT NOT NULL CHECK (length(collection) BETWEEN 1 AND 64),
  id         TEXT NOT NULL CHECK (length(id) BETWEEN 1 AND 128),
  data       TEXT NOT NULL CHECK (json_valid(data)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (collection, id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS docs_by_updated ON docs (collection, updated_at);
CREATE TABLE IF NOT EXISTS assets (
  id         TEXT PRIMARY KEY,
  name       TEXT NOT NULL,
  mime       TEXT NOT NULL,
  size       INTEGER NOT NULL,
  created_at TEXT NOT NULL
);
"""


def _bad(msg: str) -> CapabilityError:
    return CapabilityError("bad_request", msg)


def _collection(c: Any) -> str:
    if not isinstance(c, str) or not COLLECTION_RE.match(c):
        raise _bad("nom de collection invalide ([A-Za-z0-9_-], 64 max)")
    return c


def _doc_id(i: Any) -> str:
    if not isinstance(i, str) or not DOC_ID_RE.match(i):
        raise _bad("identifiant de document invalide ([A-Za-z0-9_.:-], 128 max)")
    return i


def _json(data: Any, *, obj: bool = False) -> str:
    if obj and not isinstance(data, dict):
        raise _bad("objet JSON attendu")
    try:
        s = json.dumps(data, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        raise _bad("données non sérialisables en JSON") from None
    if len(s.encode()) > MAX_DOC:
        raise CapabilityError("too_large", "document trop gros (1 Mo max)")
    return s


def _path(field: Any) -> str:
    if not isinstance(field, str) or not FIELD_RE.match(field):
        raise _bad(f"nom de champ invalide : {str(field)[:40]}")
    return "$." + field


def _scalar(v: Any) -> Any:
    if isinstance(v, bool):
        return 1 if v else 0             # json_extract rend true/false sous forme 1/0
    if v is None or isinstance(v, (int, float, str)):
        return v
    raise _bad("valeur de filtre scalaire attendue")


class ArtifactDB:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """Connexion fermée en sortie ; ``with conn:`` à l'intérieur pour une transaction."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_SCHEMA)
            yield conn
        finally:
            conn.close()

    def _size_ok(self, conn: sqlite3.Connection) -> None:
        pages = conn.execute("PRAGMA page_count").fetchone()[0]
        size = conn.execute("PRAGMA page_size").fetchone()[0]
        if pages * size > MAX_DB:
            raise CapabilityError("quota_exceeded", "base pleine (50 Mo)")

    @staticmethod
    def _row(r: sqlite3.Row) -> dict[str, Any]:
        return {"id": r["id"], "data": json.loads(r["data"]), "created_at": r["created_at"], "updated_at": r["updated_at"]}

    # ── API jarvis.db ────────────────────────────────────────────────────
    def get(self, collection: Any, doc_id: Any) -> dict[str, Any] | None:
        c, i = _collection(collection), _doc_id(doc_id)
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM docs WHERE collection = ? AND id = ?", (c, i)).fetchone()
        return self._row(r) if r else None

    def set(self, collection: Any, doc_id: Any, data: Any) -> dict[str, Any]:
        c, i, s = _collection(collection), _doc_id(doc_id), _json(data)
        ts = now()
        with self._conn() as conn, conn:
            self._size_ok(conn)
            exists = conn.execute("SELECT 1 FROM docs WHERE collection = ? AND id = ?", (c, i)).fetchone()
            if not exists:
                n = conn.execute("SELECT count(*) FROM docs WHERE collection = ?", (c,)).fetchone()[0]
                if n >= MAX_DOCS:
                    raise CapabilityError("quota_exceeded", "collection pleine (10 000 documents)")
            conn.execute(
                "INSERT INTO docs (collection, id, data, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (collection, id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
                (c, i, s, ts, ts),
            )
            r = conn.execute("SELECT * FROM docs WHERE collection = ? AND id = ?", (c, i)).fetchone()
        return self._row(r)

    def update(self, collection: Any, doc_id: Any, patch: Any) -> dict[str, Any] | None:
        """Fusionne ``patch`` dans le document (RFC 7396 : une clé à null est retirée)."""
        c, i, s = _collection(collection), _doc_id(doc_id), _json(patch, obj=True)
        with self._conn() as conn, conn:
            self._size_ok(conn)
            cur = conn.execute(
                "UPDATE docs SET data = json_patch(data, ?), updated_at = ? WHERE collection = ? AND id = ?",
                (s, now(), c, i),
            )
            if cur.rowcount == 0:
                return None
            r = conn.execute("SELECT * FROM docs WHERE collection = ? AND id = ?", (c, i)).fetchone()
            if len(r["data"].encode()) > MAX_DOC:
                raise CapabilityError("too_large", "document trop gros (1 Mo max)")
        return self._row(r)

    def delete(self, collection: Any, doc_id: Any) -> bool:
        c, i = _collection(collection), _doc_id(doc_id)
        with self._conn() as conn, conn:
            return conn.execute("DELETE FROM docs WHERE collection = ? AND id = ?", (c, i)).rowcount > 0

    def list(self, collection: Any, opts: Any = None) -> dict[str, Any]:
        """Page de documents triés par id ; ``after`` = dernier id de la page précédente."""
        c = _collection(collection)
        opts = opts if isinstance(opts, dict) else {}
        limit = self._limit(opts.get("limit"))
        after = opts.get("after")
        sql, params = "SELECT * FROM docs WHERE collection = ?", [c]
        if after is not None:
            sql += " AND id > ?"
            params.append(_doc_id(after))
        sql += " ORDER BY id LIMIT ?"
        params.append(limit + 1)
        with self._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        items = [self._row(r) for r in rows[:limit]]
        return {"items": items, "next": items[-1]["id"] if len(rows) > limit else None}

    def query(self, collection: Any, q: Any = None) -> list[dict[str, Any]]:
        c = _collection(collection)
        q = q if isinstance(q, dict) else {}
        where = q.get("where") or {}
        if not isinstance(where, dict) or len(where) > 16:
            raise _bad("where : objet de 16 conditions max")
        clauses, params = ["collection = ?"], [c]
        for field, cond in where.items():
            expr = field if field in _META_COLS else "json_extract(data, ?)"
            fparams = [] if field in _META_COLS else [_path(field)]
            if isinstance(cond, dict):
                if not cond:
                    raise _bad("condition vide")
                for op, val in cond.items():
                    if op == "$in":
                        if not isinstance(val, list) or not 1 <= len(val) <= 100:
                            raise _bad("$in : liste de 1 à 100 valeurs")
                        clauses.append(f"{expr} IN ({', '.join('?' * len(val))})")
                        params += fparams + [_scalar(v) for v in val]
                    elif op in _OPS:
                        if val is None and op in ("$eq", "$ne"):
                            clauses.append(f"{expr} IS {'NOT ' if op == '$ne' else ''}NULL")
                            params += fparams
                        else:
                            clauses.append(f"{expr} {_OPS[op]} ?")
                            params += fparams + [_scalar(val)]
                    else:
                        raise _bad(f"opérateur inconnu : {str(op)[:20]}")
            elif cond is None:
                clauses.append(f"{expr} IS NULL")
                params += fparams
            else:
                clauses.append(f"{expr} = ?")
                params += fparams + [_scalar(cond)]
        order = q.get("order_by") or "id"
        if not isinstance(order, str):
            raise _bad("order_by : chaîne attendue")
        desc = order.startswith("-")
        field = order.lstrip("-")
        if field in _META_COLS:
            order_sql, oparams = field, []
        else:
            order_sql, oparams = "json_extract(data, ?)", [_path(field)]
        sql = (f"SELECT * FROM docs WHERE {' AND '.join(clauses)} ORDER BY {order_sql} {'DESC' if desc else 'ASC'}, id"
               " LIMIT ?")
        with self._conn() as conn:
            rows = conn.execute(sql, params + oparams + [self._limit(q.get("limit"))]).fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _limit(v: Any) -> int:
        if v is None:
            return 100
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= MAX_LIMIT:
            raise _bad(f"limit : entier de 1 à {MAX_LIMIT}")
        return v

    # ── assets (métadonnées ; les octets sont dans <id>/assets/) ─────────
    def asset_add(self, asset_id: str, name: str, mime: str, size: int) -> dict[str, Any]:
        with self._conn() as conn, conn:
            conn.execute("INSERT OR IGNORE INTO assets (id, name, mime, size, created_at) VALUES (?, ?, ?, ?, ?)",
                         (asset_id, name, mime, size, now()))
            r = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return dict(r)

    def asset_get(self, asset_id: str) -> dict[str, Any] | None:
        if not self.path.is_file():
            return None
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM assets WHERE id = ?", (asset_id,)).fetchone()
        return dict(r) if r else None

    def asset_list(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY created_at DESC LIMIT 500")]
