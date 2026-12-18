"""D'où viennent les images des outils caméra (camera_look, who_is_there, face_enroll, camera_live, camera_scan,
object_focus) : la webcam USB du PC ou le flux MJPEG du satellite (Pi).

`JARVIS_CAMERA_SOURCE` (alias `CAMERA_SOURCE`) :
  local     : la webcam du PC (`JARVIS_CAMERA_DEVICE`, /dev/video0 par défaut) ;
  satellite : le flux du Pi, tel qu'annoncé par sa capacité `camera.capture` (port et chemin), sur l'hôte du satellite ;
  auto      : (défaut) la webcam du PC si le périphérique existe, sinon le satellite.

Le flux du Pi est lu avec le jeton salon (`JARVIS_SALON_TOKEN`, en-tête Authorization). Ni l'adresse ni le jeton ne
sortent d'ici : les messages d'erreur remontent au cerveau et à l'interface, ils ne nomment que « la caméra du PC » ou
« la caméra du satellite ».
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any
from urllib import parse, request

logger = logging.getLogger("jarvis.vision.camera_source")

SATELLITE_ID = "pi-salon"
FLUX_DEFAUT = "/stream.mjpg"
TIMEOUT_S = 4.0
SOI, EOI = b"\xff\xd8", b"\xff\xd9"
TAMPON_MAX = 4 * 1024 * 1024          # flux corrompu sans fin de JPEG : on repart de zéro plutôt que d'enfler


def mode() -> str:
    v = (os.environ.get("JARVIS_CAMERA_SOURCE") or os.environ.get("CAMERA_SOURCE") or "auto").strip().lower()
    return v if v in ("local", "satellite", "auto") else "auto"


def local_device() -> str:
    return os.environ.get("JARVIS_CAMERA_DEVICE", "/dev/video0")


def choose() -> str:
    """« local », « satellite », ou « » si aucune caméra n'est disponible."""
    m = mode()
    if m != "auto":
        return m
    if os.path.exists(local_device()):
        return "local"
    return "satellite" if satellite_stream_url() else ""


def label(source: str | None = None) -> str:
    return {"local": "la caméra du PC", "satellite": "la caméra du satellite"}.get(source or choose(), "la caméra")


def _flux_annonce() -> str:
    """`metadata.mjpeg` de la capacité camera.capture du satellite (« :8768/stream.mjpg »), ou « »."""
    try:
        from jarvis_core.modules.satellites.satellite_salon.satellite import _registre

        reg = _registre()
        dev = reg.get_device(SATELLITE_ID) if reg is not None else None
        cap = (dev.capabilities if dev is not None else {}).get("camera.capture")
        meta = getattr(cap, "metadata", None) if cap is not None else None
        if meta is None and isinstance(cap, dict):
            meta = cap.get("metadata")
        return str((meta or {}).get("mjpeg") or "").strip()
    except Exception:  # noqa: BLE001 — registre absent (tests, Core pas monté)
        return ""


def satellite_stream_url() -> str | None:
    """URL du flux MJPEG du satellite (jamais journalisée). None : satellite introuvable."""
    from jarvis_core.modules.satellites.satellite_salon import satellite

    base = satellite.adresses()
    if base is None:
        return None
    cam = parse.urlsplit(base["camera"])
    annonce = _flux_annonce()
    if annonce.startswith(("http://", "https://")):
        return annonce
    port, chemin = cam.port, FLUX_DEFAUT
    if annonce:
        p = parse.urlsplit(f"http://h{annonce}" if annonce.startswith(":") else f"http://h/{annonce.lstrip('/')}")
        port, chemin = p.port or port, p.path or FLUX_DEFAUT
    return f"http://{cam.hostname}:{port}{chemin}"


class SatelliteCapture:
    """Lit le flux MJPEG du satellite avec l'interface de `cv2.VideoCapture` (isOpened, read, set, release).

    Un fil lit le flux en continu et ne garde que la dernière image complète : un lecteur plus lent que le flux
    (reconnaissance de gestes, détection d'objets) ne prend jamais de retard sur le direct."""

    local = False

    def __init__(self, url: str, token: str = "", *, width: int = 0, timeout: float = TIMEOUT_S, opener=None):
        self.width = width
        self._resp = None
        self._cond = threading.Condition()
        self._dernier: bytes | None = None
        self._numero = 0                # numéro de la dernière image reçue
        self._rendu = 0                 # numéro de la dernière image rendue par read()
        h = {"Accept": "multipart/x-mixed-replace, image/jpeg"}
        if token:
            h["Authorization"] = f"Bearer {token}"
        try:
            self._resp = (opener or request.urlopen)(request.Request(url, headers=h), timeout=timeout)
            if getattr(self._resp, "status", 200) != 200:
                self.release()
        except Exception as exc:  # noqa: BLE001 — l'URL n'est jamais dans le message
            logger.info("caméra du satellite injoignable · %s", type(exc).__name__)
            self._resp = None
        if self._resp is not None:
            threading.Thread(target=self._lire, name="jarvis-cam-satellite", daemon=True).start()

    def isOpened(self) -> bool:  # noqa: N802 — même nom que cv2.VideoCapture
        return self._resp is not None

    def set(self, *_: Any) -> bool:
        return False                    # taille et cadence sont fixées par le satellite

    def _lire(self) -> None:
        buf = b""
        while True:
            r = self._resp
            if r is None:
                break
            try:
                data = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            except Exception:  # noqa: BLE001
                data = b""
            if not data:
                break
            buf += data
            dernier = None
            while True:
                a = buf.find(SOI)
                b = buf.find(EOI, a + 2) if a >= 0 else -1
                if a < 0 or b < 0:
                    break
                dernier, buf = buf[a:b + 2], buf[b + 2:]
            if dernier is not None:
                with self._cond:
                    self._dernier, self._numero = dernier, self._numero + 1
                    self._cond.notify_all()
            if len(buf) > TAMPON_MAX:
                buf = buf[-65536:]
        self.release()

    def read_jpeg(self, deadline_s: float = TIMEOUT_S) -> bytes | None:
        """La dernière image complète reçue, plus récente que la précédente rendue. None : flux coupé ou muet."""
        with self._cond:
            ok = self._cond.wait_for(lambda: self._numero > self._rendu or self._resp is None, deadline_s)
            if not ok or self._numero <= self._rendu:
                return None
            self._rendu = self._numero
            return self._dernier

    def read(self):
        import cv2
        import numpy as np

        jpeg = self.read_jpeg()
        if jpeg is None:
            return False, None
        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return False, None
        if self.width and img.shape[1] > self.width:
            img = cv2.resize(img, (self.width, int(img.shape[0] * self.width / img.shape[1])))
        return True, img

    def release(self) -> None:
        r, self._resp = self._resp, None
        with self._cond:
            self._cond.notify_all()
        if r is not None:
            try:
                r.close()
            except Exception:  # noqa: BLE001
                pass


class _LocalCapture:
    """`cv2.VideoCapture` sur la webcam du PC, marqué `local` (préchauffage de l'exposition)."""

    local = True

    def __init__(self, width: int, height: int):
        import cv2

        self.cap = cv2.VideoCapture(local_device(), cv2.CAP_V4L2)
        if self.cap.isOpened():
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    def isOpened(self) -> bool:  # noqa: N802
        return self.cap.isOpened()

    def set(self, *a: Any) -> bool:
        return self.cap.set(*a)

    def read(self):
        return self.cap.read()

    def release(self) -> None:
        self.cap.release()


def open_capture(width: int = 1280, height: int = 720, source: str | None = None):
    """Ouvre la caméra choisie. Lève RuntimeError (message sans adresse) si aucune ne s'ouvre."""
    src = source or choose()
    if src == "local":
        cap = _LocalCapture(width, height)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError("caméra du PC introuvable ou déjà utilisée par une autre application")
        return cap
    if src == "satellite":
        url = satellite_stream_url()
        if not url:
            raise RuntimeError("caméra du satellite introuvable : le Pi ne s'est pas annoncé au Core")
        cap = SatelliteCapture(url, (os.environ.get("JARVIS_SALON_TOKEN") or "").strip(), width=width)
        if not cap.isOpened():
            raise RuntimeError("caméra du satellite injoignable (Pi éteint, caméra absente ou jeton refusé)")
        return cap
    raise RuntimeError("aucune caméra : pas de webcam sur le PC et pas de satellite annoncé")
