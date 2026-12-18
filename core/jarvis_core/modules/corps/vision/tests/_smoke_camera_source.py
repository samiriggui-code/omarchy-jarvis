"""Source caméra des outils (12/10) : webcam du PC ou flux MJPEG du satellite, jamais d'adresse ni de jeton dans les
messages et les journaux.

Faux satellite local (flux multipart de vrais JPEG, jeton exigé) ; aucun Pi ni webcam requis.

    cd core && .venv/bin/python -m jarvis_core.modules.corps.vision.tests._smoke_camera_source
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

FAILS: list[str] = []
JETON = "jeton-salon-de-test"


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _port_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _jpeg(n: int) -> bytes:
    """Image unie 1280×720 dont la teinte code le numéro d'image (n × 4)."""
    img = np.full((720, 1280, 3), (n * 4) % 256, np.uint8)
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()


def _numero(img) -> int:
    return int(round(float(img.mean()) / 4))


class _Flux(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):  # noqa: N802
        if self.headers.get("Authorization") != f"Bearer {JETON}":
            self.send_response(401)
            self.end_headers()
            return
        if self.path != "/stream.mjpg":
            self.send_response(404)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=cadre")
        self.end_headers()
        try:
            for n in range(1, 60):
                j = _jpeg(n)
                self.wfile.write(b"--cadre\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(j) + j + b"\r\n")
                self.wfile.flush()
                time.sleep(1 / 30)
        except (BrokenPipeError, ConnectionResetError):
            pass


def main() -> int:
    port = _port_libre()
    srv = ThreadingHTTPServer(("127.0.0.1", port), _Flux)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    for var in ("JARVIS_SALON_SPEAKER_URL", "JARVIS_SALON_CAM_HOST", "CAMERA_SOURCE", "JARVIS_CAMERA_SOURCE"):
        os.environ.pop(var, None)
    os.environ.update({
        "JARVIS_SATELLITE_URL": "http://127.0.0.1:1",
        "JARVIS_SALON_CAM_URL": f"http://127.0.0.1:{port}/stream.mjpg",
        "JARVIS_SALON_TOKEN": JETON,
        "JARVIS_CAMERA_DEVICE": "/dev/aucune-webcam-ici",
    })

    from jarvis_core.modules.satellites.satellite_salon import satellite
    from jarvis_core.vision import camera_source as cs

    journal = io.StringIO()
    h = logging.StreamHandler(journal)
    logging.getLogger("jarvis").addHandler(h)
    logging.getLogger("jarvis").setLevel(logging.DEBUG)

    print("— choix de la source")
    check("défaut = auto", cs.mode() == "auto")
    os.environ["CAMERA_SOURCE"] = "SATELLITE"
    check("alias CAMERA_SOURCE accepté", cs.mode() == "satellite")
    os.environ["JARVIS_CAMERA_SOURCE"] = "n'importe quoi"
    check("valeur inconnue → auto", cs.mode() == "auto")
    os.environ.pop("JARVIS_CAMERA_SOURCE")
    os.environ.pop("CAMERA_SOURCE")
    check("auto sans webcam du PC → satellite", cs.choose() == "satellite")
    with tempfile.NamedTemporaryFile() as faux_peripherique:
        os.environ["JARVIS_CAMERA_DEVICE"] = faux_peripherique.name
        check("auto avec webcam du PC → local", cs.choose() == "local")
    os.environ["JARVIS_CAMERA_DEVICE"] = "/dev/aucune-webcam-ici"
    os.environ["JARVIS_CAMERA_SOURCE"] = "local"
    check("local forcé reste local", cs.choose() == "local")
    os.environ["JARVIS_CAMERA_SOURCE"] = "satellite"

    print("— flux annoncé par la capacité camera.capture")

    class _Cap:
        metadata = {"mjpeg": f":{port}/stream.mjpg"}

    class _Dev:
        capabilities = {"camera.capture": _Cap()}

    class _Reg:
        def get_device(self, _id):
            return _Dev()

    vrai_registre = satellite._registre
    os.environ["JARVIS_SALON_CAM_URL"] = "http://127.0.0.1:9/autre.mjpg"   # mauvais port : seule l'annonce est juste
    satellite._registre = lambda: _Reg()
    url = cs.satellite_stream_url()
    check("port et chemin pris dans l'annonce", url == f"http://127.0.0.1:{port}/stream.mjpg", str(url))
    satellite._registre = vrai_registre
    os.environ["JARVIS_SALON_CAM_URL"] = f"http://127.0.0.1:{port}/stream.mjpg"

    print("— lecture du flux")
    cap = cs.open_capture(1280, 720)
    check("flux ouvert", cap.isOpened() and not cap.local)
    ok, img = cap.read()
    check("image décodée en 1280×720", ok and img is not None and img.shape[:2] == (720, 1280))
    premier = _numero(img) if ok else 0
    time.sleep(0.5)
    ok, img = cap.read()
    check("lecteur lent : rend la dernière image, pas la suivante", ok and _numero(img) >= premier + 8,
          f"{premier} → {_numero(img) if ok else '?'}")
    cap.release()
    petit = cs.open_capture(640, 480)
    ok, img = petit.read()
    check("réduction à la largeur demandée (gestes, direct)", ok and img.shape[1] == 640)
    petit.release()

    print("— refus et absence : jamais d'adresse ni de jeton")
    os.environ["JARVIS_SALON_TOKEN"] = "mauvais-jeton"
    try:
        cs.open_capture()
        check("jeton refusé → erreur", False)
    except RuntimeError as exc:
        msg = str(exc)
        check("jeton refusé → erreur lisible", "satellite" in msg, msg)
        check("message sans adresse ni port ni jeton", "127.0.0.1" not in msg and str(port) not in msg and "jeton-" not in msg)
    os.environ["JARVIS_SALON_TOKEN"] = JETON
    satellite_adresses = satellite.adresses
    satellite.adresses = lambda: None
    try:
        cs.open_capture()
        check("satellite inconnu → erreur", False)
    except RuntimeError as exc:
        check("satellite inconnu → « ne s'est pas annoncé »", "annoncé" in str(exc), str(exc))
    satellite.adresses = satellite_adresses

    print("— outils du cerveau sur le flux du satellite")
    from jarvis_core.modules.corps.vision import camera_tools as ct

    with tempfile.TemporaryDirectory() as d:
        ct.SHOTS = Path(d)
        r = asyncio.run(ct.camera_look.handler({"wait": 0, "question": "test"}))
        parts = r.get("content") or []
        image = next((p for p in parts if p.get("type") == "image"), None)
        texte = " ".join(p.get("text", "") for p in parts if p.get("type") == "text")
        check("camera_look renvoie une image du satellite", image is not None and not r.get("is_error"), texte)
        check("camera_look dit d'où vient la photo", "satellite" in texte, texte)
        check("photo enregistrée pour l'interface", any(Path(d).glob("cam-*.png")))
        r = asyncio.run(ct.who_is_there.handler({}))
        texte = " ".join(p.get("text", "") for p in r.get("content") or [])
        check("who_is_there lit le satellite (image vide → pas de visage)",
              not r.get("is_error") and ("visage" in texte or "enregistré" in texte), texte)

    sortie = journal.getvalue()
    check("journaux sans adresse ni jeton", "127.0.0.1" not in sortie and JETON not in sortie and "mauvais-jeton" not in sortie,
          sortie[-300:])
    srv.shutdown()
    print("\n" + ("TOUT VERT" if not FAILS else f"{len(FAILS)} ÉCHEC(S) : " + " · ".join(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
