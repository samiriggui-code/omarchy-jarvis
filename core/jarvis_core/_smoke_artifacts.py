"""Preuve Artefacts — stockage, jarvis.db, contrôle des capacités, bridge, serveur, génération.

Sans réseau ni Claude : jarvis.ask, jarvis.data et le modèle sont remplacés par des
fonctions de test. Tout s'écrit dans un dossier temporaire.

    .venv/bin/python -m jarvis_core._smoke_artifacts
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import socket
import sqlite3
import sys
import tempfile
import threading
from http.client import HTTPConnection
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_TMP = tempfile.mkdtemp(prefix="jarvis-artifacts-")
os.environ["JARVIS_ARTIFACTS_DIR"] = _TMP
with socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    os.environ["JARVIS_ARTIFACTS_PORT"] = str(_s.getsockname()[1])
os.environ["JARVIS_304_PUBLIC_PATHS"] = "/api/stats,/api/public/"

from .artifacts import generate, server, store  # noqa: E402
from .artifacts.bridge import Bridge  # noqa: E402
from .artifacts.capabilities import Audit, CapabilityError, check, normalize_capabilities  # noqa: E402
from .artifacts.data_sources import check_304_path  # noqa: E402
from .artifacts.db import ArtifactDB  # noqa: E402
from .artifacts.shell import inject_sdk  # noqa: E402

OK, KO = "  \033[32mOK\033[0m  ", "  \033[31mÉCHEC\033[0m  "
_failures: list[str] = []


def check_(label: str, condition: bool, detail: str = "") -> None:
    print((OK if condition else KO) + label + (f" — {detail}" if detail and not condition else ""))
    if not condition:
        _failures.append(label)


def raises(fn, code: str | None = None) -> bool:
    try:
        fn()
    except CapabilityError as exc:
        return code is None or exc.code == code
    except store.StoreError:
        return code is None
    return False


PAGE = "<!doctype html><html><head><title>t</title><script>window.x=1</script></head><body>ok</body></html>"


def test_store() -> None:
    print("\n— stockage")
    m = store.create(title="Test", description="d", capabilities=["db"], html=PAGE, prompt="p")
    aid = m["id"]
    check_("id conforme", bool(store.ID_RE.match(aid)))
    check_("v1 sur disque", (Path(_TMP) / aid / "versions/v1/index.html").is_file())
    m2 = store.publish(aid, PAGE.replace("ok", "v2"), capabilities=["db", "ask"])
    check_("publication → v2", m2["current"] == 2 and len(m2["versions"]) == 2)
    check_("l'URL sert la dernière version", "v2" in store.html(aid))
    check_("v1 conservée", "v2" not in store.html(aid, 1))
    check_("capacités de la v2 dans meta", store.load(aid)["capabilities"] == ["ask", "db"])
    check_("id invalide refusé (../)", raises(lambda: store.load("../etc")))
    check_("capacité inconnue refusée", raises(lambda: store.create(title="x", description="", capabilities=["shell"], html=PAGE),
                                               "unknown_capability"))
    check_("liste", any(a["id"] == aid for a in store.list_all()))


def test_capabilities() -> None:
    print("\n— contrôle des capacités")
    meta = {"capabilities": ["db", "data:github"]}
    check_("db déclarée → acceptée", check(meta, "db", "get", {}) == "db")
    check_("ask non déclarée → refus", raises(lambda: check(meta, "ask", "ask", {}), "capability_not_declared"))
    check_("data:github déclarée → acceptée", check(meta, "data", "query", {"source": "github"}) == "data:github")
    check_("data:ichivol non déclarée → refus",
           raises(lambda: check(meta, "data", "query", {"source": "ichivol"}), "capability_not_declared"))
    check_("source inconnue → refus", raises(lambda: check(meta, "data", "query", {"source": "/etc"}), "unknown_source"))
    check_("méthode inconnue → refus", raises(lambda: check(meta, "db", "drop", {}), "unknown_method"))
    check_("capacité inconnue → refus", raises(lambda: check(meta, "__proto__", "get", {}), "unknown_capability"))
    check_("normalisation (doublons, tri)", normalize_capabilities(["db", "ask", "db"]) == ["ask", "db"])


def test_db() -> None:
    print("\n— jarvis.db (SQLite par artefact)")
    db = ArtifactDB(Path(_TMP) / "dbtest" / "data.sqlite")
    db.set("taches", "t1", {"titre": "pain", "fait": False, "prio": 2, "meta": {"tag": "courses"}})
    db.set("taches", "t2", {"titre": "lait", "fait": True, "prio": 5})
    db.set("taches", "t3", {"titre": "œufs", "fait": False, "prio": 9})
    check_("get", db.get("taches", "t1")["data"]["titre"] == "pain")
    check_("get absent → None", db.get("taches", "zz") is None)
    u = db.update("taches", "t1", {"fait": True, "prio": None})
    check_("update fusionne (null retire la clé)", u["data"]["fait"] is True and "prio" not in u["data"]
           and u["data"]["titre"] == "pain")
    check_("update absent → None", db.update("taches", "zz", {"a": 1}) is None)
    q = db.query("taches", {"where": {"fait": False}})
    check_("query booléen", [d["id"] for d in q] == ["t3"])
    q = db.query("taches", {"where": {"prio": {"$gte": 5}}, "order_by": "-prio"})
    check_("query $gte + tri décroissant", [d["id"] for d in q] == ["t3", "t2"])
    q = db.query("taches", {"where": {"titre": {"$in": ["lait", "pain"]}}})
    check_("query $in", sorted(d["id"] for d in q) == ["t1", "t2"])
    q = db.query("taches", {"where": {"meta.tag": "courses"}})
    check_("query champ imbriqué", [d["id"] for d in q] == ["t1"])
    q = db.query("taches", {"where": {"prio": None}})
    check_("query null", [d["id"] for d in q] == ["t1"])
    page1 = db.list("taches", {"limit": 2})
    page2 = db.list("taches", {"limit": 2, "after": page1["next"]})
    check_("list paginé", [d["id"] for d in page1["items"]] == ["t1", "t2"] and [d["id"] for d in page2["items"]] == ["t3"]
           and page2["next"] is None)
    check_("delete", db.delete("taches", "t2") and not db.delete("taches", "t2"))
    check_("injection dans un nom de champ refusée",
           raises(lambda: db.query("taches", {"where": {"a') OR 1=1 --": 1}}), "bad_request"))
    check_("injection dans order_by refusée", raises(lambda: db.query("taches", {"order_by": "x; DROP TABLE docs"}), "bad_request"))
    check_("opérateur inconnu refusé", raises(lambda: db.query("taches", {"where": {"a": {"$where": "1"}}}), "bad_request"))
    check_("collection invalide refusée", raises(lambda: db.set("../x", "a", {}), "bad_request"))
    check_("document trop gros refusé", raises(lambda: db.set("c", "big", "x" * (2**20 + 10)), "too_large"))
    check_("limit hors bornes refusé", raises(lambda: db.list("taches", {"limit": 10_000}), "bad_request"))
    check_("table docs toujours là", db.get("taches", "t3") is not None)


class FakeData:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    async def __call__(self, source: str, query: object) -> object:
        self.calls.append((source, query))
        return {"source": source}


def test_bridge() -> Bridge:
    print("\n— bridge")
    audit = Audit(Path(_TMP) / "_audit.sqlite")
    data = FakeData()
    asks: list[str] = []

    async def fake_ask(prompt: str) -> str:
        asks.append(prompt)
        return "réponse"

    b = Bridge(audit=audit, base_url="http://jarvis.localhost:1", ask=fake_ask, data=data,
               viewer=lambda: {"id": "owner", "name": "Test", "role": "owner"})
    a = store.create(title="B", description="", capabilities=["db", "ask", "assets", "viewer", "data:github"], html=PAGE)["id"]
    n = store.create(title="N", description="", capabilities=[], html=PAGE)["id"]
    run = asyncio.run

    r = run(b.call(n, {"cap": "db", "method": "set", "args": {"collection": "c", "id": "x", "data": {}}}))
    check_("capacité non déclarée → refus", r == {"ok": False, "error": "capability_not_declared",
                                                  "message": "capacité « db » non déclarée"}, str(r))
    check_("refus : rien écrit", not (Path(_TMP) / n / "data.sqlite").exists())
    r = run(b.call(a, {"cap": "db", "method": "set", "args": {"collection": "c", "id": "x", "data": {"v": 1}}}))
    check_("db.set déclaré → ok", r["ok"] and r["result"]["data"] == {"v": 1}, str(r))
    r = run(b.call(a, {"cap": "db", "method": "get", "args": {"collection": "c", "id": "x"}}))
    check_("db.get relit la valeur", r["ok"] and r["result"]["data"] == {"v": 1})
    check_("bases isolées par artefact", (Path(_TMP) / a / "data.sqlite").is_file()
           and not (Path(_TMP) / n / "data.sqlite").exists())
    r = run(b.call(a, {"cap": "data", "method": "query", "args": {"source": "ichivol", "query": "portfolios"}}))
    check_("data:ichivol non déclarée → refus, source jamais appelée",
           r["error"] == "capability_not_declared" and not data.calls, str(r))
    r = run(b.call(a, {"cap": "data", "method": "query", "args": {"source": "github", "query": {"q": "repos"}}}))
    check_("data:github déclarée → relayée", r["ok"] and data.calls == [("github", {"q": "repos"})], str(r))
    r = run(b.call(a, {"cap": "ask", "method": "ask", "args": {"prompt": "bonjour"}}))
    check_("ask → texte", r == {"ok": True, "result": {"text": "réponse"}}, str(r))
    r = run(b.call(a, {"cap": "ask", "method": "ask", "args": {"prompt": "x" * 9000}}))
    check_("ask : prompt trop long refusé", r["error"] == "too_large")
    b._asks[a].extend([0.0] * 0)
    for _ in range(40):
        r = run(b.call(a, {"cap": "ask", "method": "ask", "args": {"prompt": "q"}}))
    check_("ask : plafond horaire", r["error"] == "rate_limited", str(r))
    r = run(b.call(a, {"cap": "viewer", "method": "get", "args": {}}))
    check_("viewer", r["ok"] and r["result"]["name"] == "Test")
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 20).decode()
    r = run(b.call(a, {"cap": "assets", "method": "upload", "args": {"name": "a.png", "type": "image/png", "data": png}}))
    check_("assets.upload", r["ok"] and r["result"]["url"].endswith(r["result"]["id"]), str(r))
    aid = r["result"]["id"]
    r = run(b.call(a, {"cap": "assets", "method": "list", "args": {}}))
    check_("assets.list", r["ok"] and [x["id"] for x in r["result"]] == [aid])
    r = run(b.call(a, {"cap": "assets", "method": "url", "args": {"id": aid}}))
    check_("assets.url", r["ok"] and r["result"].endswith(f"/assets/{a}/{aid}"))
    r = run(b.call(a, {"cap": "assets", "method": "upload", "args": {"name": "x.html", "type": "text/html",
                                                                     "data": base64.b64encode(b"<script>").decode()}}))
    check_("assets : HTML refusé", r["error"] == "bad_request")
    r = run(b.call(a, {"cap": "assets", "method": "upload", "args": {"name": "x.svg", "type": "image/svg+xml", "data": "AA=="}}))
    check_("assets : SVG refusé", r["error"] == "bad_request")
    r = run(b.call("zzzzzz", {"cap": "db", "method": "get", "args": {}}))
    check_("artefact inconnu → not_found", r["error"] == "not_found")
    r = run(b.call(a, "pas un objet"))
    check_("charge utile invalide → refus", r["ok"] is False)

    rows = audit.recent(n)
    check_("journal : refus enregistré", rows and rows[0]["allowed"] == 0 and rows[0]["capability"] == "db"
           and rows[0]["error"] == "capability_not_declared", str(rows[:1]))
    rows = audit.recent(a)
    check_("journal : appels acceptés avec durée", any(r["allowed"] == 1 and r["duration_ms"] is not None for r in rows))
    conn = sqlite3.connect(Path(_TMP) / "_audit.sqlite")
    dump = "\n".join(map(str, conn.execute("SELECT * FROM calls").fetchall()))
    conn.close()
    check_("journal : ni prompt ni contenu", "bonjour" not in dump and "réponse" not in dump and '"v": 1' not in dump)
    return b


def test_sdk_injection() -> None:
    print("\n— injection du SDK")
    out = inject_sdk(PAGE, "http://jarvis.localhost:8769")
    check_("SDK avant le premier script de la page", out.index("window.jarvis") < out.index("window.x=1")
           if "window.jarvis" in out else out.index('"jarvis"') < out.index("window.x=1"))
    check_("origine du shell écrite dans le SDK", 'SHELL = "http://jarvis.localhost:8769"' in out)
    check_("page sans <head>", inject_sdk("<p>x</p>", "o").startswith("<script>"))


def _http(method: str, path: str, *, body: object = None, headers: dict | None = None):
    port = int(os.environ["JARVIS_ARTIFACTS_PORT"])
    c = HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"jarvis.localhost:{port}", **(headers or {})}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json")
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = (r.status, dict(r.getheaders()), r.read())
    c.close()
    return out


class FakeGen:
    GenerationError = generate.GenerationError

    async def new(self, prompt: str) -> dict:
        m = store.create(title="Gen", description="", capabilities=[], html=PAGE, prompt=prompt)
        return {"id": m["id"], "version": 1, "title": "Gen", "capabilities": [], "warnings": []}

    async def edit(self, aid: str, prompt: str) -> dict:
        m = store.publish(aid, PAGE)
        return {"id": aid, "version": m["current"], "title": m["title"], "capabilities": [], "warnings": []}


def test_server(b: Bridge) -> None:
    print("\n— serveur HTTP")
    app = server.App(b, generator=FakeGen())
    srv = server.make_server(app)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = int(os.environ["JARVIS_ARTIFACTS_PORT"])
    origin = f"http://jarvis.localhost:{port}"
    a = store.create(title="S <b>", description="", capabilities=["db"], html=PAGE)["id"]

    st, h, body = _http("GET", f"/a/{a}")
    page = body.decode()
    check_("shell 200", st == 200)
    check_("shell : iframe sandbox allow-scripts sans allow-same-origin",
           'sandbox="allow-scripts"' in page and "allow-same-origin" not in page)
    check_("shell : titre échappé", "S &lt;b&gt;" in page)
    check_("shell : CSP à nonce, pas de cadre", "script-src 'nonce-" in h["Content-Security-Policy"]
           and h.get("X-Frame-Options") == "DENY")
    check_("shell : capacités de meta.json", '"capabilities": ["db"]' in page)
    token = page.split('"token": "')[1].split('"')[0]

    st, h, body = _http("GET", f"/raw/{a}/v1")
    csp = h["Content-Security-Policy"]
    check_("raw : CSP sandbox allow-scripts", csp.startswith("sandbox allow-scripts;"))
    check_("raw : connect-src 'none'", "connect-src 'none'" in csp)
    check_("raw : scripts seulement inline + CDN",
           "script-src 'unsafe-inline' 'unsafe-eval' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net https://unpkg.com;" in csp)
    check_("raw : SDK injecté", b"Object.defineProperty(window, \"jarvis\"" in body)
    check_("raw : version inexistante → 404", _http("GET", f"/raw/{a}/v9")[0] == 404)

    call = {"cap": "db", "method": "set", "args": {"collection": "c", "id": "k", "data": {"x": 1}}}
    st, _, body = _http("POST", f"/api/{a}/call", body=call, headers={"X-Jarvis-Token": token})
    check_("API sans Origin → 403", st == 403)
    st, _, body = _http("POST", f"/api/{a}/call", body=call, headers={"Origin": "https://evil.example", "X-Jarvis-Token": token})
    check_("API d'une autre origine → 403", st == 403)
    st, _, body = _http("POST", f"/api/{a}/call", body=call, headers={"Origin": "null", "X-Jarvis-Token": token})
    check_("API depuis l'iframe (origine opaque) → 403", st == 403)
    st, _, body = _http("POST", f"/api/{a}/call", body=call, headers={"Origin": origin, "X-Jarvis-Token": "x" * 64})
    check_("API mauvais jeton → 403", st == 403)
    other = store.create(title="O", description="", capabilities=["db"], html=PAGE)["id"]
    st, _, body = _http("POST", f"/api/{other}/call", body=call, headers={"Origin": origin, "X-Jarvis-Token": token})
    check_("jeton d'un autre artefact → 403", st == 403)
    st, _, body = _http("POST", f"/api/{a}/call", body=call, headers={"Origin": origin, "X-Jarvis-Token": token})
    check_("API shell + jeton → ok", st == 200 and json.loads(body)["ok"], body[:200].decode())
    st, _, body = _http("POST", f"/api/{a}/call", body={"cap": "ask", "method": "ask", "args": {"prompt": "x"}},
                        headers={"Origin": origin, "X-Jarvis-Token": token})
    check_("backend revérifie la capacité (ask non déclarée)", json.loads(body)["error"] == "capability_not_declared")
    st, _, _ = _http("POST", f"/api/{a}/denied", body={"cap": "ask", "method": "ask"},
                     headers={"Origin": origin, "X-Jarvis-Token": token})
    check_("refus du shell journalisé", st == 200 and b.audit.recent(a)[0]["error"] == "denied_by_shell")

    port_ = int(os.environ["JARVIS_ARTIFACTS_PORT"])
    c = HTTPConnection("127.0.0.1", port_, timeout=5)
    c.request("GET", f"/a/{a}", headers={"Host": "evil.example"})
    check_("Host inconnu (DNS rebinding) → 421", c.getresponse().status == 421)
    c.close()

    st, _, _ = _http("POST", "/api/artifacts", body={"prompt": "x"})
    check_("génération sans jeton admin → 403", st == 403)
    tok = server.admin_token()
    check_("jeton admin en 0600", oct((Path(_TMP) / ".admin_token").stat().st_mode & 0o777) == "0o600")
    st, _, _ = _http("POST", "/api/artifacts", body={"prompt": "x"}, headers={"X-Jarvis-Admin": tok, "Origin": origin})
    check_("génération depuis un navigateur → 403", st == 403)
    st, _, body = _http("POST", "/api/artifacts", body={"prompt": "x"}, headers={"X-Jarvis-Admin": tok})
    res = json.loads(body)
    check_("génération avec jeton admin → ok", st == 200 and res["ok"] and res["url"].endswith(f"/a/{res['id']}"))
    st, _, body = _http("POST", f"/api/artifacts/{res['id']}/edit", body={"prompt": "y"}, headers={"X-Jarvis-Admin": tok})
    check_("édition → v2", st == 200 and json.loads(body)["version"] == 2)
    srv.shutdown()


def test_strict() -> None:
    """Les artefacts écrits par Jarvis (afficher_artefact) : la CSP demandée, au mot près, et un cadre qui ne laisse partir nulle part."""
    print("\n— artefact strict, dans l'interface")
    from .modules.corps.interface import artifact_tools
    from .socle.util import ui_hook

    srv = server.make_server(server.App(Bridge(audit=Audit(Path(_TMP) / "_a2.sqlite"), base_url=server.base_url())))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    vus: list[dict] = []
    avant, enfant = ui_hook.emit, artifact_tools._child
    ui_hook.emit, artifact_tools._child = vus.append, lambda: False   # type: ignore[assignment]
    try:
        r = asyncio.run(artifact_tools.afficher_artefact.handler({"titre": "Mes <b>jours", "html": PAGE}))
        m = next(v for v in vus if v.get("kind") == "artefact")
        check_("créé, gardé et annoncé à l'interface par le canal habituel", not r.get("isError") and store.load(m["id"])["profil"] == "strict" and m["version"] == 1, str(r))
        st, h, body = _http("GET", f"/raw/{m['id']}/v1")
        check_("la page : exactement la CSP demandée", h["Content-Security-Policy"] == "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'", h["Content-Security-Policy"])
        check_("la page : servie telle quelle, sans SDK ni jeton", body.decode() == PAGE)
        st, h, body = _http("GET", f"/cadre/{m['id']}/v1")
        c = h["Content-Security-Policy"]
        check_("le cadre : une seule page dedans, l'interface seule autour, aucun script", f"/raw/{m['id']}/v1;" in c and "frame-ancestors http://127.0.0.1:8768" in c and "script" not in c and "allow-same-origin" not in body.decode() and 'sandbox="allow-scripts"' in body.decode() and "&lt;b&gt;" in body.decode(), c)
        vieux = store.create(title="V", description="", capabilities=[], html=PAGE)["id"]
        check_("un ancien artefact, plus permissif, n'entre pas dans l'interface", _http("GET", f"/cadre/{vieux}/v1")[0] == 404)
        n = len(store.list_all())
        r = asyncio.run(artifact_tools.afficher_artefact.handler({"titre": "x", "html": "<p>sk-ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6</p>"}))
        check_("une clé dans la page : refusée, rien n'est écrit", r.get("isError") or r.get("is_error"), str(r))
        artifact_tools._child = lambda: True   # type: ignore[assignment]
        r = asyncio.run(artifact_tools.afficher_artefact.handler({"titre": "x", "html": PAGE}))
        check_("un enfant : refusé", (r.get("isError") or r.get("is_error")) and len(store.list_all()) == n, str(r))
    finally:
        ui_hook.emit, artifact_tools._child = avant, enfant
        srv.shutdown()
        srv.server_close()


def test_generate() -> None:
    print("\n— génération")
    seen: list[str] = []
    html1 = ("<!doctype html><html><head><script src=\"https://evil.example/x.js\"></script></head><body>"
             "<script>jarvis.db.list('notes'); jarvis.data('github', {q:'repos'})</script></body></html>")

    async def fake(prompt: str, *, system: str) -> str:
        seen.append(prompt)
        n = len(seen)
        return (f'<artifact_meta>{{"title": "Notes {n}", "description": "d", "capabilities": ["viewer", "shell"]}}</artifact_meta>\n'
                f"<artifact_html>\n{html1.replace('notes', f'notes{n}')}\n</artifact_html>")

    res = asyncio.run(generate.new("un bloc-notes", complete=fake))
    check_("new : capacités = utilisées + déclarées connues", res["capabilities"] == ["data:github", "db", "viewer"], str(res))
    check_("new : script hors CDN signalé", any("evil.example" in w for w in res["warnings"]))
    check_("new : prompt système impose le SDK et le try/catch", "jarvis.db.get" in generate.SYSTEM
           and "try/catch" in generate.SYSTEM and "prefers-color-scheme" in generate.SYSTEM)
    res2 = asyncio.run(generate.edit(res["id"], "ajoute un bouton", complete=fake))
    check_("edit : version actuelle renvoyée au modèle", "notes1" in seen[1] and "ajoute un bouton" in seen[1])
    check_("edit : publie v2", res2["version"] == 2 and "notes2" in store.html(res["id"]))

    async def bad(prompt: str, *, system: str) -> str:
        return "désolé"

    try:
        asyncio.run(generate.new("x", complete=bad))
        check_("réponse sans HTML → erreur", False)
    except generate.GenerationError:
        check_("réponse sans HTML → erreur", True)


def test_304() -> None:
    print("\n— 304notmodified (lecture seule)")
    check_("chemin public listé accepté", check_304_path("/api/stats") == "/api/stats")
    check_("préfixe public accepté", check_304_path("/api/public/top?n=5").startswith("/api/public/"))
    check_("/internal/* refusé", raises(lambda: check_304_path("/internal/admin"), "forbidden"))
    check_("/INTERNAL refusé", raises(lambda: check_304_path("/INTERNAL"), "forbidden"))
    check_("../ encodé refusé", raises(lambda: check_304_path("/api/public/%2e%2e/internal/x"), "forbidden"))
    check_("chemin non listé refusé", raises(lambda: check_304_path("/api/users"), "forbidden"))
    check_("URL absolue refusée", raises(lambda: check_304_path("//evil.example/x"), "forbidden"))


def main() -> int:
    test_store()
    test_capabilities()
    test_db()
    b = test_bridge()
    test_sdk_injection()
    test_server(b)
    test_strict()
    test_generate()
    test_304()
    print()
    if _failures:
        print(f"{len(_failures)} échec(s) : {', '.join(_failures)}")
        return 1
    print("tout est vert")
    return 0


if __name__ == "__main__":
    sys.exit(main())
