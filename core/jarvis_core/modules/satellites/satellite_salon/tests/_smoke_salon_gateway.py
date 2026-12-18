"""Smoke passerelle des sessions Claude (satellite → Core), HTTP réel sur un port libre, sans voix ni HUD.

    python -m jarvis_core.tests salon_gateway
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import tempfile
from pathlib import Path
from urllib import request
from urllib.error import HTTPError

JETON = "jeton-de-test"


def check(label: str, cond: bool) -> None:
    status = "OK" if cond else "FAIL"
    print(f"  [{status}] {label}")
    if not cond:
        raise SystemExit(1)


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _appel(base: str, methode: str, chemin: str, corps: dict | None = None, *, jeton: str | None = JETON,
           client: str | None = "portable") -> tuple[int, dict]:
    h = {"Content-Type": "application/json"}
    if jeton:
        h["Authorization"] = f"Bearer {jeton}"
    if client:
        h["X-Jarvis-Client"] = client
    data = json.dumps(corps).encode() if corps is not None else None
    req = request.Request(base + chemin, data=data, headers=h, method=methode)
    try:
        with request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


async def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    projets = tmp / "Projects"
    coord = projets / "demo" / ".agents" / "coordination"
    coord.mkdir(parents=True)
    (coord / "etat.json").write_text(json.dumps({"cible": "main", "faits": ["B1"], "bloques": [], "essais": {}}))
    (coord / "TACHES.json").write_text(json.dumps({"backend": [
        {"id": "B1", "titre": "Squelette", "consigne": "x", "criteres": ["y"]},
        {"id": "B2", "titre": "Annonce", "consigne": "x", "criteres": ["y"]}], "front": []}))

    os.environ["JARVIS_SALON_TOKEN"] = JETON
    from jarvis_core.modules.satellites.satellite_salon import salon_gateway as G
    from jarvis_core.modules.dev.sessions import studio_tools

    studio_tools.PROJECTS = projets
    G._dossier = lambda: tmp / "gateway"                         # type: ignore[assignment]
    dits: list[str] = []
    notifs: list[tuple[str, str]] = []

    async def speak(t: str) -> None:
        dits.append(t)

    async def notify(m: str, lvl: str) -> None:
        notifs.append((m, lvl))

    async def gateway(m: str, p: str, c: str, d: dict) -> tuple[int, dict]:
        return await G.traiter(m, p, c, d, speak=speak, notify=notify)

    from jarvis_core.modules.satellites.satellite_salon.salon_ingest import start_salon_ingest

    port = _port()
    srv = start_salon_ingest(asyncio.get_running_loop(), lambda d: asyncio.sleep(0, {"ok": True}),
                             gateway=gateway, host="127.0.0.1", port=port)
    base = f"http://127.0.0.1:{port}"
    a = lambda *x, **k: asyncio.to_thread(_appel, base, *x, **k)  # noqa: E731

    try:
        print("\n1. Authentification")
        code, _ = await a("GET", "/v1/gateway/etat", jeton=None)
        check("sans jeton → 401", code == 401)
        code, _ = await a("GET", "/v1/gateway/etat", jeton="faux")
        check("mauvais jeton → 401", code == 401)
        code, r = await a("GET", "/v1/gateway/etat", client=None)
        check("sans X-Jarvis-Client → 400", code == 400)

        print("\n2. État")
        code, r = await a("GET", "/v1/gateway/etat")
        check("200 + ok", code == 200 and r["ok"] is True)
        p = r["etat"]["projets"]
        check("projet demo lu, 1 lot intégré sur 2", len(p) == 1 and p[0]["projet"] == "demo"
              and p[0]["lots_integres"] == 1 and p[0]["lots_total"] == 2)
        check("pas de journal exposé", "journal" not in p[0])

        print("\n3. Dire / notifier")
        code, r = await a("POST", "/v1/gateway/dire", {"texte": "Bonjour du portable"})
        check("dire → 200, Jarvis parle", code == 200 and dits == ["Bonjour du portable"])
        code, _ = await a("POST", "/v1/gateway/dire", {"texte": ""})
        check("texte vide → 422", code == 422)
        code, _ = await a("POST", "/v1/gateway/dire", {"texte": "x" * (G.MAX_TEXTE + 1)})
        check("texte trop long → 422", code == 422)
        code, _ = await a("GET", "/v1/gateway/dire")
        check("mauvaise méthode → 405", code == 405)
        code, _ = await a("POST", "/v1/gateway/notifier", {"titre": "Build", "message": "vert"})
        check("notifier → 200", code == 200 and notifs[-1] == ("Build — vert", "info"))

        print("\n4. Consigne : proposée, jamais exécutée")
        code, r = await a("POST", "/v1/gateway/consigne", {"consigne": "Lance B2", "projet": "demo"}, client="telephone")
        check("200, recu + accord_requis", code == 200 and r == {"ok": True, "recu": True, "accord_requis": True})
        en = G.consignes_en_attente()
        check("notée dans consignes.jsonl", en[-1]["consigne"] == "Lance B2" and en[-1]["client"] == "telephone")
        check("annoncée (écran + voix)", notifs[-1][1] == "warning" and "telephone" in dits[-1])
        code, r = await a("GET", "/v1/gateway/etat")
        check("état compte la consigne en attente", r["etat"]["consignes_en_attente"] == 1)

        print("\n5. Limite par client")
        G.reset()
        codes = [(await a("POST", "/v1/gateway/notifier", {"titre": "t", "message": "m"}, client="cloud"))[0]
                 for _ in range(G.PAR_MINUTE + 1)]
        check(f"{G.PAR_MINUTE} passent puis 429", codes[:-1] == [200] * G.PAR_MINUTE and codes[-1] == 429)
        code, _ = await a("POST", "/v1/gateway/notifier", {"titre": "t", "message": "m"}, client="portable")
        check("un autre client n'est pas freiné", code == 200)

        print("\n6. Sans JARVIS_SALON_TOKEN, la passerelle est fermée")
        os.environ["JARVIS_SALON_TOKEN"] = ""
        code, _ = await a("GET", "/v1/gateway/etat", jeton=None)
        check("→ 403", code == 403)
        os.environ["JARVIS_SALON_TOKEN"] = JETON

        code, _ = await a("GET", "/v1/gateway/inconnue")
        check("route inconnue → 404", code == 404)
    finally:
        srv.shutdown()
    print("\nPasserelle OK")


if __name__ == "__main__":
    asyncio.run(main())
