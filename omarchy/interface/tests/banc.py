"""Banc d'essai de l'interface : la VRAIE page (out/), dans le moteur de la surcouche (WebKitGTK 4.1, rendu GPU), pilotée
par un faux Core (WebSocket local). La fenêtre est hors de l'écran (x = -6000) et transparente : rien n'apparaît sur
les bureaux. Utilisé par les tests de bout en bout (e2e_*.py).
"""
from __future__ import annotations

import base64
import functools
import hashlib
import http.server
import json
import socket
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gtk, GtkLayerShell, WebKit2  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "out"


class FauxCore:
    """Serveur WebSocket minimal (une page cliente), envoi de trames texte seulement."""

    def __init__(self) -> None:
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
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


class Banc:
    def __init__(self) -> None:
        self.core = FauxCore()
        h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        s = WebKit2.Settings()   # comme overlay.py
        s.set_enable_webgl(True)
        s.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ALWAYS)
        s.set_media_playback_requires_user_gesture(False)
        s.set_enable_mediasource(True)
        self.web = WebKit2.WebView(settings=s, website_policies=WebKit2.WebsitePolicies(autoplay=WebKit2.AutoplayPolicy.ALLOW))
        self.win = Gtk.Window()
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.BACKGROUND)
        GtkLayerShell.set_namespace(self.win, "jarvis-test")
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.LEFT, -6000)
        self.win.set_size_request(1920, 1080)
        self.win.set_opacity(0.0)
        self.recus: list[str] = []
        ucm = self.web.get_user_content_manager()
        ucm.register_script_message_handler("jarvis")
        ucm.connect("script-message-received::jarvis", lambda _u, r: self.recus.append(
            (r.get_js_value() if hasattr(r, "get_js_value") else r).to_string()))
        self.win.add(self.web)
        self.win.show_all()
        self.web.load_uri(f"http://127.0.0.1:{self.http.server_address[1]}/?ws={self.core.port}")
        self.attendre("return !!document.querySelector('canvas')", 20)
        t = time.time()
        while not self.core.client and time.time() - t < 5:
            self.pump(0.2)

    def pump(self, sec: float) -> None:
        t = time.time()
        while time.time() - t < sec:
            Gtk.main_iteration_do(False)
            time.sleep(0.01)

    def js(self, code: str) -> object:
        box: list = []
        self.web.evaluate_javascript(f"JSON.stringify((()=>{{{code}}})())", -1, None, None, None,
                                     lambda w, r: box.append(w.evaluate_javascript_finish(r)))
        t = time.time()
        while not box and time.time() - t < 5:
            Gtk.main_iteration_do(False)
        return json.loads(box[0].to_string()) if box else None

    def attendre(self, cond: str, max_s: float) -> float | None:
        t0 = time.time()
        while time.time() - t0 < max_s:
            if self.js(cond):
                return time.time() - t0
            self.pump(0.25)
        return None

    def molette(self, x: float, y: float, crans: int) -> None:
        """Un VRAI événement de molette GTK à (x, y) dans la page (crans > 0 : vers le bas) — comme la souris."""
        fen = self.web.get_window()
        for _ in range(abs(crans)):
            ev = Gdk.Event.new(Gdk.EventType.SCROLL)
            ev.scroll.window = fen
            ev.scroll.send_event = True
            ev.scroll.time = Gtk.get_current_event_time()
            ev.scroll.x, ev.scroll.y = x, y
            ev.scroll.direction = Gdk.ScrollDirection.DOWN if crans > 0 else Gdk.ScrollDirection.UP
            seat = Gdk.Display.get_default().get_default_seat()
            ev.set_device(seat.get_pointer())
            self.web.event(ev)
            self.pump(0.05)

    def fermer(self) -> None:
        self.win.destroy()
        self.http.shutdown()
