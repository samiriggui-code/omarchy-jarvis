"""Gestes de la main devant la caméra (MediaPipe Gesture Recognizer, dans le Core).

  ✌️ V            → réveille Jarvis (comme « Hey Jarvis »)
  ✋ main ouverte  → au repos : réveille Jarvis (on lui fait signe) ; si quelque chose joue : PAUSE de tout
                     (sa voix, le brief, les vidéos de l'interface, les lecteurs du PC) — rien n'est coupé
  ✊ poing         → reprend exactement ce que ✋ a mis en pause (ou le brief en pause)
  ☝️ index levé    → ouvre / ferme l'interface plein écran
  👍 pouce levé    → « oui » à une question simple (jamais une confirmation sensible)

La caméra est lue en continu à basse cadence (≈ 7 images/s, 640×480) ; elle est
rendue dès qu'un outil caméra (photo, visage) la demande. Un geste doit être
tenu ≈ 0,5 s pour compter. JARVIS_GESTURES=0 pour couper.
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

logger = logging.getLogger("jarvis.gestures")
MODEL = Path(__file__).resolve().parents[1] / "vision" / "data" / "gesture_recognizer.task"
_WANTED = {"Victory", "Open_Palm", "Closed_Fist", "Thumb_Up", "Pointing_Up"}
_MIN_SCORE = 0.5   # pièce peu éclairée : la main ouverte plafonne vers 0,55
_HOLD = 3            # images consécutives (≈ 0,4 s)
_PAUSE_MAIN, _PAUSE_REPOS = 0.1, 0.2      # pause entre deux images : une main dans le champ, personne
_COOLDOWN_S = 2.5
last_read = [0.0]      # instant (monotonic) de la dernière image lue : preuve que la caméra marche VRAIMENT
# ☝️ (interface) : une main posée sur la souris ressemble à un index levé (0,50-0,60 en continu le 11/10, l'interface
# s'ouvrait et se fermait toute seule). Il faut un index NET (≥ 0,80), tenu ≈ 1,5 s, et 6 s entre deux bascules.
_POINT_MIN, _POINT_HOLD, _POINT_COOLDOWN_S = 0.80, 12, 6.0
# Fenêtre de contrôle (jarvis-camera-preview) : tant que ce fichier existe, chaque image
# annotée (geste vu + score) est écrite pour la fenêtre.
PREVIEW_FLAG = Path.home() / ".cache/jarvis/camera_preview"
PREVIEW_IMG = Path.home() / ".cache/jarvis/camera_preview.jpg"

# ── Caméra en direct dans l'interface : objets encadrés (EfficientDet, 80 objets courants) ──
OBJ_MODEL = MODEL.parent / "efficientdet_lite0.tflite"
LIVE = threading.Event()          # allumé par l'outil camera_live
live_jpeg: bytes = b""            # dernière image annotée (servie par le relais : /camera/live.jpg)
live_seen: list[str] = []         # objets nommés pendant la séance, dans l'ordre
# L'objet « en focus » (carré jaune) : le plus grand objet montré ; image brute + cadre pour le gros plan.
focus: dict[str, Any] = {"label": "", "box": None, "frame": None, "shot": ""}
# Scan de la surface : ligne de balayage pendant l'analyse, puis chaque objet repéré par Jarvis encadré
# (boîtes en fractions de l'image en miroir, telle qu'affichée).
scan: dict[str, Any] = {"active": False, "t0": 0.0, "boxes": []}
last_frame: list[Any] = [None]
_live_until = [0.0]
LIVE_MAX_S = 600
_FR = {
    "person": "personne", "bicycle": "vélo", "car": "voiture", "motorcycle": "moto", "airplane": "avion", "bus": "bus",
    "train": "train", "truck": "camion", "boat": "bateau", "traffic light": "feu tricolore", "fire hydrant": "bouche d'incendie",
    "stop sign": "panneau stop", "parking meter": "parcmètre", "bench": "banc", "bird": "oiseau", "cat": "chat", "dog": "chien",
    "horse": "cheval", "sheep": "mouton", "cow": "vache", "elephant": "éléphant", "bear": "ours", "zebra": "zèbre",
    "giraffe": "girafe", "backpack": "sac à dos", "umbrella": "parapluie", "handbag": "sac à main", "tie": "cravate",
    "suitcase": "valise", "frisbee": "frisbee", "skis": "skis", "snowboard": "snowboard", "sports ball": "ballon",
    "kite": "cerf-volant", "baseball bat": "batte", "baseball glove": "gant de baseball", "skateboard": "skateboard",
    "surfboard": "planche de surf", "tennis racket": "raquette", "bottle": "bouteille", "wine glass": "verre à vin",
    "cup": "tasse", "fork": "fourchette", "knife": "couteau", "spoon": "cuillère", "bowl": "bol", "banana": "banane",
    "apple": "pomme", "sandwich": "sandwich", "orange": "orange", "broccoli": "brocoli", "carrot": "carotte",
    "hot dog": "hot-dog", "pizza": "pizza", "donut": "donut", "cake": "gâteau", "chair": "chaise", "couch": "canapé",
    "potted plant": "plante", "bed": "lit", "dining table": "table", "toilet": "toilettes", "tv": "télévision",
    "laptop": "ordinateur portable", "mouse": "souris", "remote": "télécommande", "keyboard": "clavier",
    "cell phone": "téléphone", "microwave": "micro-ondes", "oven": "four", "toaster": "grille-pain", "sink": "évier",
    "refrigerator": "frigo", "book": "livre", "clock": "horloge", "vase": "vase", "scissors": "ciseaux",
    "teddy bear": "ours en peluche", "hair drier": "sèche-cheveux", "toothbrush": "brosse à dents",
}
# Meubles et décor : encadrés mais pas annoncés (on veut l'objet qu'on montre).
_DECOR = {"person", "chair", "couch", "bed", "dining table", "potted plant", "tv", "refrigerator", "oven", "sink", "toilet", "vase"}


def live(on: bool) -> None:
    if on:
        live_seen.clear()
        _live_until[0] = time.monotonic() + LIVE_MAX_S
        LIVE.set()
    else:
        LIVE.clear()


def _hand_box(res, w: int, h: int) -> tuple[int, int, int, int] | None:
    """Zone autour de la main (élargie vers le haut) : là où se trouve l'objet qu'on tient."""
    if not res.hand_landmarks:
        return None
    xs = [lm.x * w for lm in res.hand_landmarks[0]]
    ys = [lm.y * h for lm in res.hand_landmarks[0]]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    s = max(x1 - x0, y1 - y0)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2 - s * 0.35
    half = s * 0.95
    bx0, by0 = int(max(0, cx - half)), int(max(0, cy - half))
    bx1, by1 = int(min(w, cx + half)), int(min(h, cy + half))
    return (bx0, by0, bx1 - bx0, by1 - by0) if bx1 - bx0 > 20 and by1 - by0 > 20 else None


def _scan_overlay(cv2, out) -> None:
    h, w = out.shape[:2]
    cyan, yel = (255, 235, 89), (0, 215, 255)
    if scan["active"]:                              # balayage : largeur puis longueur, en boucle
        ov = out.copy()
        for gx in range(0, w, 40):
            cv2.line(ov, (gx, 0), (gx, h), cyan, 1)
        for gy in range(0, h, 40):
            cv2.line(ov, (0, gy), (w, gy), cyan, 1)
        cv2.addWeighted(ov, 0.12, out, 0.88, 0, out)
        ph = ((time.monotonic() - scan["t0"]) % 3.2) / 1.6
        for k, a in ((0, 0.9), (6, 0.45), (14, 0.2)):
            ov = out.copy()
            if ph < 1:
                y = int(ph * h) - k
                cv2.line(ov, (0, y), (w, y), cyan, 3)
            else:
                x = int((ph - 1) * w) - k
                cv2.line(ov, (x, 0), (x, h), cyan, 3)
            cv2.addWeighted(ov, a, out, 1 - a, 0, out)
        cv2.putText(out, "SCAN EN COURS", (12, h - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.6, cyan, 1, cv2.LINE_AA)
    for i, o in enumerate(scan["boxes"]):
        try:
            x0, y0, x1, y1 = (float(v) for v in o["box"])
        except Exception:  # noqa: BLE001
            continue
        if max(x0, y0, x1, y1) > 1.5:               # pixels plutôt que fractions
            x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
        X0, Y0, X1, Y1 = int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)
        col = yel if i == len(scan["boxes"]) - 1 and scan["active"] else cyan
        L = max(10, int(min(X1 - X0, Y1 - Y0) * 0.25))
        ov = out.copy()
        cv2.rectangle(ov, (X0, Y0), (X1, Y1), col, 1)
        cv2.addWeighted(ov, 0.6, out, 0.4, 0, out)
        for (cx, cy, dx, dy) in ((X0, Y0, 1, 1), (X1, Y0, -1, 1), (X0, Y1, 1, -1), (X1, Y1, -1, -1)):
            cv2.line(out, (cx, cy), (cx + dx * L, cy), col, 3)
            cv2.line(out, (cx, cy), (cx, cy + dy * L), col, 3)
        label = f"{i + 1}. {str(o.get('nom', '?')).upper()}"[:28]
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        ty = max(th + 6, Y0 - 5)
        cv2.rectangle(out, (X0, ty - th - 5), (X0 + tw + 8, ty + 3), (25, 18, 8), -1)
        cv2.putText(out, label, (X0 + 4, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1, cv2.LINE_AA)


def _hud(cv2, img, dets, hand_box=None, top=None) -> bytes:
    """Image en miroir, chaque objet pris dans une « cage » holographique (coins + étiquette) ;
    l'objet en focus (`top`, ou l'objet inconnu tenu en main) dans un carré jaune."""
    out = cv2.flip(img, 1)
    h, w = out.shape[:2]
    if scan["active"] or scan["boxes"]:
        _scan_overlay(cv2, out)
        return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 72])[1].tobytes()
    if top is not None:
        b = top.bounding_box
        focus.update(label=top.categories[0].category_name, box=(b.origin_x, b.origin_y, b.width, b.height), frame=img)
    elif hand_box is not None:                     # objet inconnu du détecteur, tenu en main
        focus.update(label="objet tenu", box=hand_box, frame=img)
        x, y, bw, bh = hand_box
        x0, y0, x1, y1 = w - (x + bw), y, w - x, y + bh
        yel = (0, 215, 255)
        cv2.rectangle(out, (x0, y0), (x1, y1), yel, 2)
        L = max(12, int(min(bw, bh) * 0.22))
        for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            cv2.line(out, (cx, cy), (cx + dx * L, cy), yel, 4)
            cv2.line(out, (cx, cy), (cx, cy + dy * L), yel, 4)
        cv2.rectangle(out, (x0, max(0, y0 - 26)), (x0 + 120, y0), (25, 18, 8), -1)
        cv2.putText(out, "OBJET ?", (x0 + 6, max(18, y0 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, yel, 1, cv2.LINE_AA)
    for d in dets:
        b = d.bounding_box
        x0, y0 = w - (b.origin_x + b.width), b.origin_y
        x1, y1 = x0 + b.width, y0 + b.height
        cat = d.categories[0]
        decor = cat.category_name in _DECOR
        is_focus = d is top
        col = (170, 170, 170) if decor else (0, 215, 255) if is_focus else (255, 235, 89)
        L = max(12, int(min(b.width, b.height) * 0.22))
        th = 1 if decor else 4 if is_focus else 2
        if is_focus:                               # carré jaune : on focalise sur l'objet montré
            cv2.rectangle(out, (x0 - 6, y0 - 6), (x1 + 6, y1 + 6), col, 2)
        for (cx, cy, dx, dy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            cv2.line(out, (cx, cy), (cx + dx * L, cy), col, th)
            cv2.line(out, (cx, cy), (cx, cy + dy * L), col, th)
        if not decor:
            ov = out.copy()
            cv2.rectangle(ov, (x0, y0), (x1, y1), col, 1)
            cv2.addWeighted(ov, 0.5, out, 0.5, 0, out)
        label = f"{_FR.get(cat.category_name, cat.category_name).upper()}  {int(cat.score * 100)}%"
        (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
        ty = max(tht + 8, y0 - 6)
        cv2.rectangle(out, (x0, ty - tht - 6), (x0 + tw + 10, ty + 4), (25, 18, 8), -1)
        cv2.putText(out, label, (x0 + 5, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 1, cv2.LINE_AA)
    return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 72])[1].tobytes()


def _preview(cv2, img, res, label: str) -> None:
    out = cv2.flip(img, 1)                      # en miroir : comme dans une glace
    h, w = out.shape[:2]
    for hand in res.hand_landmarks or []:
        for lm in hand:
            cv2.circle(out, (int((1 - lm.x) * w), int(lm.y * h)), 3, (255, 235, 89), -1)
    txt = label or ("main vue" if res.hand_landmarks else "pas de main")
    cv2.rectangle(out, (0, 0), (w, 36), (20, 20, 20), -1)
    cv2.putText(out, txt, (10, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (89, 235, 255) if label else (200, 200, 200), 2)
    tmp = PREVIEW_IMG.with_suffix(".tmp.jpg")
    cv2.imwrite(str(tmp), out)
    tmp.replace(PREVIEW_IMG)


def _loop(on_gesture, on_object) -> None:
    global live_jpeg
    import cv2
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision

    from jarvis_core.modules.corps.vision.camera_tools import _cam_lock, gesture_yield
    from ..vision import camera_source

    rec = vision.GestureRecognizer.create_from_options(vision.GestureRecognizerOptions(
        base_options=BaseOptions(model_asset_path=str(MODEL)), running_mode=vision.RunningMode.VIDEO,
        num_hands=2, min_hand_detection_confidence=0.6, min_tracking_confidence=0.5))
    logger.info("gestes prêts (✌️ réveil · ✋ pause · ✊ reprise · ☝️ interface · 👍 oui · deux mains)")
    det = None
    streak: dict[str, int] = {}
    announced: dict[str, float] = {}
    was_live, frames = False, 0
    background: set[str] = set()            # déjà posés quand la caméra s'allume : encadrés, pas annoncés
    first_seen: dict[str, float] = {}
    t0 = time.monotonic()
    last_ts = 0
    recent: deque[str] = deque(maxlen=_HOLD)
    fired: dict[str, float] = {}
    point_n = 0
    while True:
        src = camera_source.choose()
        # Flux du satellite : ouvert seulement pour la caméra en direct (pas de gestes à distance, pas de flux
        # permanent sur le Wi-Fi du Pi).
        if not src or (src == "satellite" and not LIVE.is_set()):
            time.sleep(1.0 if not src else 0.3)
            continue
        if gesture_yield.is_set() or not _cam_lock.acquire(timeout=1):
            time.sleep(0.3)
            continue
        cap = None
        pause = 0.0                      # on ne dort JAMAIS en tenant la caméra (verrou relâché d'abord)
        try:
            try:
                cap = camera_source.open_capture(640, 480, src)
            except RuntimeError as exc:
                if src == "satellite":
                    logger.info("caméra en direct : %s", exc)
                pause = 10.0 if src == "local" else 3.0
                continue
            fails = 0
            while not gesture_yield.is_set() and (cap.local or LIVE.is_set()):
                ok, img = cap.read()
                if not ok:
                    fails += 1
                    if fails > 20:
                        break
                    time.sleep(0.2)
                    continue
                fails = 0
                last_read[0] = time.monotonic()
                ts = max(last_ts + 1, int((time.monotonic() - t0) * 1000))
                last_ts = ts
                res = rec.recognize_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
                                                       data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), ts)
                # Deux mains suivies : on garde le geste le plus net, main droite ou gauche.
                cands = [h[0] for h in (res.gestures or []) if h and h[0].category_name != "None"]
                g = max(cands, key=lambda c: c.score) if cands else (res.gestures[0][0] if res.gestures and res.gestures[0] else None)
                name = g.category_name if g is not None and g.score >= _MIN_SCORE else ""
                if LIVE.is_set():
                    if time.monotonic() > _live_until[0]:
                        LIVE.clear()
                    if det is None and OBJ_MODEL.exists():
                        det = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                            base_options=BaseOptions(model_asset_path=str(OBJ_MODEL)), running_mode=vision.RunningMode.VIDEO,
                            score_threshold=0.45, max_results=6))
                    dets = det.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB,
                                                         data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), ts).detections if det else []
                    now_o = time.monotonic()
                    last_frame[0] = img
                    if not was_live:                 # nouvelle séance
                        was_live, frames = True, 0
                        streak.clear(); announced.clear(); background.clear(); first_seen.clear()
                        scan.update(active=False, boxes=[])
                    frames += 1
                    lab = lambda d: d.categories[0].category_name  # noqa: E731
                    objs = [d for d in dets if lab(d) not in _DECOR]
                    for d in objs:
                        first_seen.setdefault(lab(d), now_o)
                    if frames <= 15:
                        background.update(lab(d) for d in objs)
                    H, W = img.shape[:2]
                    hand = None
                    if res.hand_landmarks:
                        xs = [lm.x * W for lm in res.hand_landmarks[0]]; ys = [lm.y * H for lm in res.hand_landmarks[0]]
                        hand = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(max(xs) - min(xs), max(ys) - min(ys)))

                    def dist(d):
                        b = d.bounding_box
                        return ((b.origin_x + b.width / 2 - hand[0]) ** 2 + (b.origin_y + b.height / 2 - hand[1]) ** 2) ** 0.5

                    held = [d for d in objs if hand and dist(d) < max(d.bounding_box.width, d.bounding_box.height) * 0.7 + hand[2]]
                    fresh = [d for d in objs if lab(d) not in background]
                    top = min(held, key=dist) if held else max(fresh, key=lambda d: first_seen[lab(d)]) if fresh else None
                    hb = _hand_box(res, W, H) if top is None and name not in _WANTED else None
                    live_jpeg = _hud(cv2, img, dets, hb, top)
                    names = {lab(d) for d in held} | {lab(d) for d in fresh}
                    if hb is not None:
                        names = {"objet tenu"}
                    for k in list(streak):
                        if k not in names:
                            streak.pop(k)
                    if scan["active"] or scan["boxes"]:
                        names = set()                # pendant / après un scan : pas d'annonces objet par objet
                    for k in names:
                        streak[k] = streak.get(k, 0) + 1
                        need, gap = (9, 12) if k == "objet tenu" else (5, 1e9)    # un objet connu : une fois par séance
                        if streak[k] == need and now_o - announced.get(k, -1e9) > gap:   # tenu un instant : un nouvel objet
                            announced[k] = now_o
                            fr = _FR.get(k, k)
                            live_seen.append(fr)
                            logger.info("objet · %s", fr)
                            on_object(fr)
                else:
                    was_live = False
                    if live_jpeg:
                        live_jpeg = b""
                if PREVIEW_FLAG.exists():
                    _preview(cv2, img, res, f"{g.category_name} {g.score:.2f}" if g is not None and g.category_name != "None" else "")
                if name == "Pointing_Up" and g.score < _POINT_MIN:
                    name = ""
                point_n = point_n + 1 if name == "Pointing_Up" else 0
                recent.append(name if name in _WANTED else "")
                now = time.monotonic()
                if (name in _WANTED and len(recent) == _HOLD and all(r == name for r in recent)
                        and (name != "Pointing_Up" or (point_n >= _POINT_HOLD and now - fired.get(name, 0) > _POINT_COOLDOWN_S))
                        and now - fired.get(name, 0) > _COOLDOWN_S and now - max(fired.values(), default=0) > 1.2):
                    fired[name] = now
                    recent.clear()
                    logger.info("geste · %s (%.2f)", name, g.score)
                    on_gesture(name)
                # Au repos, sans main dans le champ : 5 images/s suffisent pour la voir arriver (10/11 : les gestes
                # prenaient 13 % d'un cœur en continu). Une main visible : 10 images/s, le geste se tient comme avant.
                time.sleep(0.02 if LIVE.is_set() else _PAUSE_MAIN if res.hand_landmarks else _PAUSE_REPOS)
        except Exception as exc:  # noqa: BLE001
            logger.warning("gestes : %s", exc)
            pause = 5.0
        finally:
            if cap is not None:
                cap.release()
                if not cap.local:                # direct du satellite terminé : l'interface n'a plus d'image
                    was_live, live_jpeg = False, b""
            _cam_lock.release()
            if pause:
                time.sleep(pause)


def start(agent: Any) -> None:
    if os.environ.get("JARVIS_GESTURES", "1") == "0":
        return
    if not MODEL.exists():
        logger.warning("gestes : modèle absent (%s) — python -m jarvis_core.vision.fetch_models", MODEL.name)
        return
    loop = asyncio.get_running_loop()

    async def handle(name: str) -> None:
        try:
            await agent.on_gesture(name)
        except Exception:  # noqa: BLE001
            logger.exception("geste %s : échec de l'action", name)

    def fire(name: str) -> None:
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(handle(name)))

    async def handle_obj(name: str) -> None:
        try:
            await agent.on_object(name)
        except Exception:  # noqa: BLE001
            logger.exception("objet %s : échec de l'annonce", name)

    def fire_obj(name: str) -> None:
        loop.call_soon_threadsafe(lambda: asyncio.ensure_future(handle_obj(name)))

    def run() -> None:
        try:
            _loop(fire, fire_obj)
        except Exception as exc:  # noqa: BLE001
            logger.warning("gestes indisponibles : %s", exc)

    threading.Thread(target=run, name="jarvis-gestures", daemon=True).start()
