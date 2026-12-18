"""Satellite du salon vu par le Core (12/10) : lecture réelle, hors ligne dit tel quel, jamais d'adresse à l'écran.

Faux satellite local (formes JSON du CONTRAT de ~/Projects/satellite-salon) sur trois ports libres ; aucun Pi requis.

    cd core && .venv/bin/python -m jarvis_core.tests satellite
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jarvis_core.modules.satellites.satellite_salon import satellite as S

FAILS: list[str] = []
ADMIN = "admin-de-test"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


NOW = time.time()
ETAT = {
    "ok": True, "ts": NOW,
    "satellite": {"device_id": "pi-salon", "version": "0.1.0", "demarre_le": NOW - 600, "uptime_s": 600, "mode": "normal"},
    "core": {"etat": "connecte", "url": "http://jarvis-core.local:8766", "source": "mdns", "dernier_contact": NOW - 5,
             "latence_ms": 18, "derniere_erreur": None},
    "annonce": {"enregistre": True, "dernier_battement": NOW - 5, "intervalle_s": 45, "capacites": ["camera.capture"]},
    "micro": {"etat": "ecoute", "muet": False, "mot_de_reveil": "hey_jarvis", "reveil_actif": True, "dernier_reveil": NOW - 200,
              "derniere_phrase": NOW - 195, "peripherique": "plughw:CARD=Camera,DEV=0"},
    "enceintes": {"etat": "pret", "derniere_lecture": NOW - 190, "peripherique": "plughw:CARD=Headphones,DEV=0"},
    "camera": {"etat": "pret", "spectateurs": 1, "flux": ":8768/stream.mjpg", "instantane": "/api/camera/instantane.jpg"},
    "freebox": {"etat": "pret", "cible": "freeplayer_android", "derniere_action": None},
    "passerelle": {"etat": "pret", "port": 8770, "jetons_actifs": 2, "clients_actifs_5min": 1, "appels_total": 3},
}
CLIENTS = {"ok": True, "clients": [
    {"jeton_id": "j_a1b2c3", "nom": "Portable", "type": "portable", "branche": True, "revoque": False,
     "dernier_usage": NOW - 30, "appels_total": 2, "dernier_outil": "jarvis_dire"},
    {"jeton_id": "j_d4e5f6", "nom": "Téléphone", "type": "telephone", "branche": False, "revoque": True,
     "dernier_usage": NOW - 9000, "appels_total": 1, "dernier_outil": "jarvis_etat"}]}
APPELS = {"ok": True, "appels": [
    {"id": "a_002", "ts": NOW - 30, "jeton_id": "j_a1b2c3", "client_nom": "Portable", "outil": "jarvis_dire", "statut": "ok",
     "duree_ms": 240, "resume": "Dire : « Le dîner est prêt »"}]}
EVENEMENTS = {"ok": True, "evenements": [
    {"id": "e_02", "ts": NOW - 60, "type": "core", "niveau": "info", "message": "Core retrouvé à http://jarvis-core.local:8766 (mdns)"},
    {"id": "e_01", "ts": NOW - 195, "type": "phrase", "niveau": "info", "message": "Phrase envoyée au Core (3,2 s)"}]}


class _Api(BaseHTTPRequestHandler):
    def log_message(self, *a) -> None:  # noqa: D102
        pass

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        chemin = self.path.split("?")[0]
        if chemin == "/api/health":
            return self._json(200, {"ok": True, "role": "satellite", "version": "0.1.0"})
        auth = self.headers.get("Authorization") or ""
        if not auth:
            return self._json(401, {"ok": False, "erreur": "non_authentifie", "message": "jeton requis"})
        if auth != f"Bearer {ADMIN}":
            return self._json(403, {"ok": False, "erreur": "interdit", "message": "jeton refusé"})
        rep = {"/api/etat": ETAT, "/api/clients": CLIENTS, "/api/appels": APPELS, "/api/evenements": EVENEMENTS}.get(chemin)
        if rep is None:
            return self._json(404, {"ok": False, "erreur": "introuvable", "message": "?"})
        self._json(200, rep)


class _Oreille(_Api):
    def do_GET(self) -> None:  # noqa: N802
        self._json(200, {"ok": True, "device": "plughw:CARD=Headphones,DEV=0", "mic": "plughw:CARD=Camera,DEV=0", "listen": True,
                         "wake": True, "wake_model": "hey_jarvis", "core": "http://jarvis-core.local:8766",
                         "player": "freebox-player.local:5555", "role": "salon-ear"})


class _Camera(_Api):
    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/health"):
            return self._json(200, {"ok": True, "role": "salon-cam"})
        if self.path.startswith("/snapshot.jpg"):
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(JPEG)))
            self.end_headers()
            self.wfile.write(JPEG)
            return
        self._json(404, {"ok": False, "error": "not found"})


def _serveur(handler: type) -> tuple[ThreadingHTTPServer, int]:
    port = _port_libre()
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def _env(**kv: str) -> None:
    for k in ("JARVIS_SATELLITE_URL", "JARVIS_SALON_SPEAKER_URL", "JARVIS_SALON_CAM_HOST", "JARVIS_SALON_CAM_URL",
              "JARVIS_SATELLITE_ADMIN_TOKEN"):
        os.environ.pop(k, None)
    os.environ.update(kv)
    S._annonces.clear()


def _sans_adresse(obj: object) -> bool:
    s = json.dumps(obj, ensure_ascii=False)
    return "192.168" not in s and "127.0.0.1" not in s and "http" not in s and ADMIN not in s


def main() -> int:
    print("1. Rien de configuré, aucune annonce")
    _env()
    v = S.lire()
    check("hors ligne, raison « aucune adresse »", not v["en_ligne"] and "aucune adresse" in v["raison"], v["raison"])
    check("aucune valeur inventée (micro, caméra, sessions vides)", v["micro"] is None and v["camera"] is None and v["sessions"] == [])

    print("2. Satellite éteint (ports fermés)")
    morts = [_port_libre() for _ in range(3)]
    _env(JARVIS_SATELLITE_URL=f"http://127.0.0.1:{morts[0]}", JARVIS_SALON_SPEAKER_URL=f"http://127.0.0.1:{morts[1]}",
         JARVIS_SALON_CAM_URL=f"http://127.0.0.1:{morts[2]}/stream.mjpg")
    t0 = time.time()
    v = S.lire()
    check("hors ligne, la raison le dit", not v["en_ligne"] and "aucun de ses ports" in v["raison"], v["raison"])
    check("réponse rapide (< 4 s)", time.time() - t0 < 4)
    check("resume hors ligne : en_ligne faux", S.resume(v)["en_ligne"] is False)
    check("pas d'image quand la caméra est éteinte", S.instantane() is None)

    oreille, p_or = _serveur(_Oreille)
    camera, p_cam = _serveur(_Camera)
    api, p_api = _serveur(_Api)
    try:
        print("3. Ancien jarvis-ear seul (cas réel du 12/10)")
        _env(JARVIS_SALON_SPEAKER_URL=f"http://127.0.0.1:{p_or}", JARVIS_SALON_CAM_URL=f"http://127.0.0.1:{morts[2]}/stream.mjpg")
        v = S.lire()
        check("en ligne, logiciel jarvis-ear, API absente", v["en_ligne"] and v["logiciel"] == "jarvis-ear" and v["api"] == "absente",
              f"{v['logiciel']} {v['api']}")
        check("micro en écoute, réveil « hey_jarvis », enceintes prêtes",
              v["micro"]["etat"] == "ecoute" and v["micro"]["mot_de_reveil"] == "hey_jarvis" and v["enceintes"]["etat"] == "pret")
        check("caméra injoignable dite telle quelle", v["camera"]["etat"] == "injoignable")
        check("raison : nouveau satellite pas installé", "pas installé" in v["raison"], v["raison"])
        check("adresse lue dans la config salon existante", v["source_adresse"] == "config_salon")
        check("vue sans adresse (Core, Freebox, Pi)", _sans_adresse(v), json.dumps(v)[:200])

        print("4. Nouveau satellite complet, jeton d'administration")
        _env(JARVIS_SATELLITE_URL=f"http://127.0.0.1:{p_api}", JARVIS_SALON_SPEAKER_URL=f"http://127.0.0.1:{p_or}",
             JARVIS_SALON_CAM_URL=f"http://127.0.0.1:{p_cam}/stream.mjpg", JARVIS_SATELLITE_ADMIN_TOKEN=ADMIN)
        v = S.lire()
        check("API ok, satellite 0.1.0", v["api"] == "ok" and v["logiciel"] == "satellite" and v["version"] == "0.1.0", v["api"])
        check("Core vu par le Pi : joint, 18 ms", v["core"]["etat"] == "connecte" and v["core"]["latence_ms"] == 18)
        check("l'URL du Core n'est pas reprise", "url" not in v["core"])
        check("micro, enceintes, caméra du Pi", v["micro"]["etat"] == "ecoute" and v["enceintes"]["etat"] == "pret"
              and v["camera"]["etat"] == "pret" and v["camera"]["spectateurs"] == 1)
        check("périphériques ALSA et flux non repris", "peripherique" not in v["micro"] and "flux" not in v["camera"])
        check("2 sessions, 1 branchée", len(v["sessions"]) == 2 and [s["nom"] for s in v["sessions"] if s["branche"]] == ["Portable"])
        check("dernier appel repris", v["appels"][0]["outil"] == "jarvis_dire" and v["appels"][0]["statut"] == "ok")
        check("journal : l'adresse du Core masquée dans le message", "(adresse)" in v["evenements"][0]["message"],
              v["evenements"][0]["message"])
        check("vue entière sans adresse ni jeton", _sans_adresse(v), json.dumps(v)[:300])
        r = S.resume(v)
        check("resume : Core joint, sessions branchées", r["core_vu_par_le_pi"] == "connecte" and r["sessions_branchees"] == ["Portable"])
        check("resume sans adresse", _sans_adresse(r))
        check("aperçu caméra : l'image du Pi", S.instantane() == JPEG)

        print("5. Jeton absent ou refusé")
        os.environ.pop("JARVIS_SATELLITE_ADMIN_TOKEN")
        v = S.lire()
        check("sans jeton : partiel, dit pourquoi, rien d'inventé", v["en_ligne"] and v["api"] == "sans_jeton" and v["sessions"] == []
              and v["core"] is None and "jeton" in v["raison"])
        os.environ["JARVIS_SATELLITE_ADMIN_TOKEN"] = "faux"
        v = S.lire()
        check("jeton faux : refusé, dit tel quel", v["api"] == "refusee" and "refuse" in v["raison"], v["api"])

        print("6. Adresse : annonce du satellite, config explicite prioritaire")
        _env(JARVIS_SALON_SPEAKER_URL="http://10.0.0.5:8767")
        S.noter_annonce("pi-salon", "10.0.0.9")
        a = S.adresses()
        check("annonce reçue → adresse de l'annonce", a["source"] == "annonce" and "10.0.0.9:8770" in a["api"], str(a))
        check("port de l'oreille repris de la config", a["oreille"].endswith(":8767"))
        S.noter_annonce("pi-salon", "127.0.0.1")
        check("annonce depuis la boucle locale ignorée", S._annonces["pi-salon"][0] == "10.0.0.9")
        os.environ["JARVIS_SATELLITE_URL"] = "http://satellite.local:9000"
        a = S.adresses()
        check("JARVIS_SATELLITE_URL l'emporte", a["source"] == "config" and a["api"] == "http://satellite.local:9000", str(a))

        print("7. Outil « satellite » et fenêtre de l'interface")
        try:
            from jarvis_core.socle.util import ui_hook
            from jarvis_core.modules.satellites.satellite_salon import satellite_tools
        except ImportError as exc:
            check("outil importable (venv du Core)", False, str(exc))
        else:
            _env(JARVIS_SATELLITE_URL=f"http://127.0.0.1:{p_api}", JARVIS_SALON_SPEAKER_URL=f"http://127.0.0.1:{p_or}",
                 JARVIS_SALON_CAM_URL=f"http://127.0.0.1:{p_cam}/stream.mjpg", JARVIS_SATELLITE_ADMIN_TOKEN=ADMIN)
            vu: list[dict] = []
            ui_hook.emit = vu.append
            try:
                rep = asyncio.run(satellite_tools.satellite.handler({"action": "journal"}))
            finally:
                ui_hook.emit = None
            fen = [m for m in vu if m.get("kind") == "satellite"]
            check("la fenêtre « satellite » s'ouvre", len(fen) == 1 and any(m.get("cmd") == "open" for m in vu))
            check("fenêtre : focus journal, sessions et journal présents",
                  fen and fen[0]["focus"] == "journal" and fen[0]["sessions"] and fen[0]["evenements"])
            check("fenêtre sans adresse ni jeton", fen and _sans_adresse(fen[0]))
            txt = rep["content"][0]["text"]
            check("réponse au cerveau : journal et sessions, sans adresse", "Portable" in txt and "phrase" in txt and _sans_adresse(txt))

            _env()
            vu.clear()
            ui_hook.emit = vu.append
            try:
                rep = asyncio.run(satellite_tools.satellite.handler({"action": "camera"}))
            finally:
                ui_hook.emit = None
            fen = [m for m in vu if m.get("kind") == "satellite"]
            check("hors ligne : la fenêtre s'ouvre quand même et dit « hors ligne »", fen and fen[0]["en_ligne"] is False and fen[0]["raison"])
            check("hors ligne : le cerveau le reçoit", '"en_ligne": false' in rep["content"][0]["text"])
    finally:
        for srv in (oreille, camera, api):
            srv.shutdown()

    print(f"\n{'TOUT VERT' if not FAILS else f'{len(FAILS)} ÉCHEC(S)'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
