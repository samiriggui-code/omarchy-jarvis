#!/usr/bin/env python3
"""Lecteur YouTube de l'interface, de bout en bout, dans le MÊME moteur que la surcouche (WebKitGTK 4.1, rendu GPU, même
politique d'autoplay). Un faux Core (WebSocket local) envoie ce que Jarvis enverrait ; on lit la page elle-même.

  /usr/bin/python3 omarchy/interface/tests/e2e_lecteur.py     (après npm run build ; réseau requis pour YouTube)

La fenêtre est posée hors de l'écran et transparente : rien n'apparaît sur les bureaux.
Vérifie : démarrage seul < 5 s AVEC le son ; pause / reprise ; agrandir sans recharger la vidéo ; une scène météo
pendant la lecture s'affiche dans l'autre colonne sans couper la vidéo ; fermer. Et Netflix & co : le trou transparent où la
surcouche pose la fenêtre Chromium (Widevine), qui suit « agrandis » et se ferme avec le panneau.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import json
import socket
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, GtkLayerShell, WebKit2  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "out"
VIDEO = "aqz-KE-bpKQ"   # Big Buck Bunny : intégrable partout
FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(label)


class FauxCore:
    """Serveur WebSocket minimal (une page cliente), envoi de trames texte seulement."""

    def __init__(self) -> None:
        self.srv = socket.socket(); self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0)); self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.client: socket.socket | None = None
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            c, _ = self.srv.accept()
            req = c.recv(4096).decode("latin-1")
            key = next(l.split(":", 1)[1].strip() for l in req.split("\r\n") if l.lower().startswith("sec-websocket-key"))
            acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
            c.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
            self.client = c
            threading.Thread(target=lambda: [None for _ in iter(lambda: c.recv(4096), b"")], daemon=True).start()

    def send(self, msg: dict) -> None:
        data = json.dumps(msg).encode()
        n = len(data)
        head = bytes([0x81, n]) if n < 126 else bytes([0x81, 126]) + n.to_bytes(2, "big") if n < 65536 else bytes([0x81, 127]) + n.to_bytes(8, "big")
        assert self.client, "la page ne s'est pas connectée"
        self.client.sendall(head + data)


def main() -> int:
    core = FauxCore()
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    http_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()

    s = WebKit2.Settings()   # comme overlay.py
    s.set_enable_webgl(True); s.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ALWAYS)
    s.set_media_playback_requires_user_gesture(False); s.set_enable_mediasource(True)
    web = WebKit2.WebView(settings=s, website_policies=WebKit2.WebsitePolicies(autoplay=WebKit2.AutoplayPolicy.ALLOW))
    win = Gtk.Window(); GtkLayerShell.init_for_window(win); GtkLayerShell.set_layer(win, GtkLayerShell.Layer.BACKGROUND)
    GtkLayerShell.set_namespace(win, "jarvis-test")
    # HORS de l'écran (x = -6000) et transparente : rien n'apparaît sur les bureaux (12/10 : posée sur la couche
    # « background », elle se voyait sur les bureaux vides).
    GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.TOP, True); GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, -6000)
    win.set_size_request(1920, 1080); win.set_opacity(0.0)
    recus: list[str] = []   # messages de la page à la surcouche (trou:…)
    ucm = web.get_user_content_manager()
    ucm.register_script_message_handler("jarvis")
    ucm.connect("script-message-received::jarvis", lambda _u, r: recus.append(
        (r.get_js_value() if hasattr(r, "get_js_value") else r).to_string()))
    win.add(web); win.show_all()
    web.load_uri(f"http://127.0.0.1:{http_srv.server_address[1]}/?ws={core.port}")

    def js(code: str) -> object:
        """Évalue dans la page (boucle GTK tournante pendant l'attente)."""
        box: list = []
        web.evaluate_javascript(f"JSON.stringify((()=>{{{code}}})())", -1, None, None, None,
                                lambda w, r: box.append(w.evaluate_javascript_finish(r)))
        t = time.time()
        while not box and time.time() - t < 5:
            Gtk.main_iteration_do(False)
        return json.loads(box[0].to_string()) if box else None

    def attendre(cond: str, max_s: float) -> float | None:
        t0 = time.time()
        while time.time() - t0 < max_s:
            if js(cond):
                return time.time() - t0
            pump(0.25)
        return None

    def pump(sec: float) -> None:
        t = time.time()
        while time.time() - t < sec:
            Gtk.main_iteration_do(False); time.sleep(0.01)

    # État réel du lecteur de la fenêtre md-youtube, quel qu'il soit : <video> (MP4 relayé par le Core) ou iframe YouTube.
    lecteur = ('const p=document.querySelector(\'[data-panel="md-youtube"]\'); const v=p&&p.querySelector("video");'
               'const f=p&&p.querySelector("[data-yt-etat]"); const el=v||f;')
    etat = lecteur + ' if(!el) return null; return v ? (v.ended?"fin":v.paused?"pause":"lecture") : f.getAttribute("data-yt-etat");'

    def est(e: str, meme_lecteur: bool = False) -> str:
        return lecteur + (' if(!el) return false; const s = v ? (v.ended?"fin":v.paused?"pause":"lecture") : f.getAttribute("data-yt-etat");'
                          ' return s==="%s"%s;' % (e, " && el.__marque===1" if meme_lecteur else ""))
    panneau = 'const p=document.querySelector(\'[data-panel="md-youtube"]\'); if(!p) return null; const r=p.getBoundingClientRect(); return {x:r.left+r.width/2, w:r.width};'

    try:
        if attendre("return !!document.querySelector('canvas')", 20) is None or not core.client:
            pump(3)
        check("la page se connecte au faux Core", core.client is not None)
        mp4 = sorted((Path.home() / ".cache/jarvis/youtube").glob("*.mp4"), key=lambda f: f.stat().st_size)
        scenarios = [("iframe YouTube", {"id": VIDEO, "src": None})]
        if mp4:   # le cas de « Dune » : vidéo courte téléchargée, relayée par le Core
            scenarios.insert(0, ("MP4 relayé par le Core", {"id": mp4[0].stem, "src": f"/youtube/{mp4[0].name}"}))
        else:
            print("  (pas de MP4 en cache : seul le lecteur intégré est testé)")
        for nom, v in scenarios:
            print(f"— {nom}", flush=True)
            core.send({"t": "text", "role": "user", "text": "mets-moi la bande-annonce"})
            pump(0.3)
            core.send({"t": "media", "kind": "youtube", "title": "Bande-annonce", **v})
            dt = attendre(est("lecture"), 12)
            check("démarre SEULE en moins de 5 s", dt is not None and dt < 5, f"{dt}")
            pump(4)
            check("toujours en lecture, avec le son (la pause du 12/10)", js(etat) == "lecture"
                  and js(lecteur + " return v ? !v.muted : true;") is True, str(js(etat)))
            js(lecteur + " if(el) el.__marque = 1; return 1;")

            core.send({"t": "media", "kind": "player_cmd", "cmd": "pause"})
            check("« pause » → en pause", attendre(est("pause"), 5) is not None, str(js(etat)))
            core.send({"t": "media", "kind": "player_cmd", "cmd": "resume"})
            check("« reprends » → en lecture", attendre(est("lecture"), 5) is not None, str(js(etat)))

            avant = js(panneau)
            core.send({"t": "media", "kind": "ui_layout", "op": "agrandir", "id": "md-youtube"})
            pump(1.6)
            apres = js(panneau) or {}
            check("« agrandis » → la vidéo s'élargit au centre", bool(avant and apres) and apres["w"] > avant["w"] * 1.4, f"{avant} → {apres}")
            check("…sans recharger la vidéo (même lecteur, toujours en lecture)", js(est("lecture", True)) is True, str(js(etat)))
            core.send({"t": "media", "kind": "ui_layout", "op": "reduire", "id": "md-youtube"})
            pump(1.6)
            check("« réduis » → elle revient à sa colonne", (js(panneau) or {}).get("w", 9999) < apres.get("w", 0) * 0.8)

            # Météo demandée pendant la lecture : nouvelle question, puis une scène qui REMPLACE.
            core.send({"t": "text", "role": "user", "text": "quel temps fait-il demain ?"})
            pump(0.5)
            core.send({"t": "media", "kind": "display", "mode": "replace", "title": "Météo · Paris",
                       "panels": [{"type": "text", "title": "Demain", "text": "Nuageux, 14 °C"},
                                  {"type": "stats", "title": "Vent", "items": [{"label": "vent", "value": "20 km/h"}], "zone": "R"}]})
            pump(2.5)
            vid = js(panneau)
            autres = js('return [...document.querySelectorAll("[data-panel]")].filter(p=>p.dataset.panel!=="md-youtube").map(p=>{const r=p.getBoundingClientRect();return {id:p.dataset.panel,x:r.left+r.width/2}});')
            largeur = js("return innerWidth;")
            check("la météo s'affiche dans d'autres fenêtres", bool(autres) and len(autres) >= 2, str(autres))
            check("…dans l'autre colonne que la vidéo (rien ne la recouvre)",
                  bool(vid and autres) and all((a["x"] < largeur / 2) != (vid["x"] < largeur / 2) for a in autres), f"{vid} {autres}")
            check("…et la vidéo continue (même lecteur, en lecture)", js(est("lecture", True)) is True, str(js(etat)))

            core.send({"t": "media", "kind": "ui_layout", "op": "fermer", "id": "md-youtube"})
            pump(1)
            check("« ferme la vidéo » → fenêtre fermée", js(panneau) is None)
            core.send({"t": "media", "kind": "ui_layout", "op": "fermer", "id": "dp-0-text-Demain"})
            core.send({"t": "media", "kind": "ui_layout", "op": "fermer", "id": "dp-1-stats-Vent"})
            pump(0.5)
        # Netflix / Prime / Disney+ / HBO Max : un trou transparent à la place du panneau, envoyé à la surcouche.
        print("— streaming (Widevine, fenêtre Chromium sous l'interface)", flush=True)
        core.send({"t": "text", "role": "user", "text": "mets Netflix ici"})
        pump(0.3)
        recus.clear()
        core.send({"t": "media", "kind": "streaming", "service": "netflix", "nom": "Netflix", "titre": ""})
        # Format depuis bc77182 : « trou:clé:x,y,l,h,largeur_page » et « trou:clé:off » (clé = streaming).
        trous = lambda: [m for m in recus if m.startswith("trou:streaming:")]
        t0 = time.time()
        while not trous() and time.time() - t0 < 5:
            pump(0.2)
        cadre = js('const r=document.querySelector("[data-trou]").getBoundingClientRect(); return [r.left,r.top,r.width,r.height].map(Math.round).join(",");')
        check("la place de la fenêtre est envoyée à la surcouche, une fois stable", bool(trous()) and trous()[-1].startswith("trou:streaming:" + str(cadre) + ","), f"{trous()} / {cadre}")
        check("…et découpée dans l'interface (on voit la fenêtre dessous)",
              "path" in str(js('return getComputedStyle(document.querySelector("[data-trou]").closest("section").firstElementChild).clipPath;')))
        n = len(trous())
        core.send({"t": "media", "kind": "ui_layout", "op": "agrandir", "id": "md-streaming"})
        t0 = time.time()
        while len(trous()) == n and time.time() - t0 < 5:
            pump(0.2)
        l1 = int(trous()[n - 1].split(":")[2].split(",")[2]) if n else 0
        l2 = int(trous()[-1].split(":")[2].split(",")[2]) if len(trous()) > n else 0
        check("« agrandis » → la fenêtre suit, plus grande", l2 > l1 * 1.4, f"{l1} → {l2}")
        core.send({"t": "media", "kind": "ui_layout", "op": "fermer", "id": "md-streaming"})
        pump(1.2)
        check("« ferme » → « trou:off » (la surcouche ferme la fenêtre, pas de son sans image)", trous()[-1:] == ["trou:streaming:off"], str(trous()[-3:]))
        # Les fenêtres RESTENT (12/10) : jamais rangées ni effacées sans qu'on le demande ; icônes rouvertes / fermées.
        print("— fenêtres qui restent, icônes de la barre du haut", flush=True)
        ids = lambda: js('return [...document.querySelectorAll("[data-panel]")].map(p=>p.dataset.panel);') or []
        def icones():
            e = [m for m in recus if m.startswith("etat:")]
            return [g["cle"] for g in json.loads(e[-1][5:]).get("rangees", [])] if e else []
        def scene(titre: str, zone: str = "L") -> None:
            core.send({"t": "media", "kind": "display", "mode": "replace", "title": titre,
                       "panels": [{"type": "text", "title": titre, "text": "contenu", "zone": zone}]})
            pump(1.2)
        scene("Home Assistant")
        ha = f"dp-0-text-Home Assistant"
        core.send({"t": "text", "role": "user", "text": "et la météo ?"})
        pump(0.8)
        check("une nouvelle demande ne range plus la fenêtre affichée", ha in ids(), str(ids()))
        scene("Météo", "R")
        # 22/12 : avant d'afficher, Jarvis fait la place ; l'ancienne fenêtre passe en icône, jamais perdue.
        check("une nouvelle demande fait la place : Home Assistant passe en icône", ha in icones() and ha not in ids() and "dp-0-text-Météo" in ids(), f"{ids()} / {icones()}")
        window_close = 'window.dispatchEvent(new Event("jarvis-close")); return 1;'
        js(window_close); pump(0.8)
        check("fermer l'interface ne vide plus les fenêtres (on les retrouve)", "dp-0-text-Météo" in ids() and ha in icones(), f"{ids()} / {icones()}")
        print("  (attente de 27 s : l'ancien effacement automatique tombait à 25 s)", flush=True)
        pump(27)
        check("toujours là 27 s plus tard, sans rien faire", "dp-0-text-Météo" in ids() and ha in icones(), f"{ids()} / {icones()}")
        core.send({"t": "media", "kind": "ui_layout", "op": "rouvrir", "id": ha})
        pump(1.2)
        core.send({"t": "media", "kind": "ui_layout", "op": "ranger", "id": ha})
        pump(1.0)
        check("« range Home Assistant » → icône dans la barre du haut", ha not in ids() and ha in icones(), f"{ids()} / {icones()}")
        core.send({"t": "media", "kind": "ui_layout", "op": "rouvrir", "id": ha})
        pump(1.2)
        check("« rouvre l'icône » → de retour à l'écran, à côté de la météo", ha in ids() and "dp-0-text-Météo" in ids() and ha not in icones(), str(ids()))
        for i in range(6):
            scene(f"Scène {i}", "LR"[i % 2])
        check("au-delà de 6 fenêtres, les plus anciennes passent en icône — jamais perdues",
              len(ids()) <= 6 and ha in icones() and ha not in ids(), f"{ids()} / {icones()}")
        core.send({"t": "media", "kind": "ui_layout", "op": "fermer", "id": ha})
        pump(0.8)
        check("« ferme l'icône » → elle disparaît de la barre", ha not in icones(), str(icones()))
    finally:
        win.destroy(); http_srv.shutdown()

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
