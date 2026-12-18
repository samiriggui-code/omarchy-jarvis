"""Les yeux de Jarvis (Holomat) : la caméra USB du poste, lue par le Core.

  - camera_look : une photo → Claude la regarde (« c'est quoi cet objet ? »,
    « combien de doigts je montre ? », « lis ce papier »).
  - who_is_there : reconnaît la personne devant la caméra (profils visage de la
    famille) et la déclare comme interlocuteur — le mode enfant suit.
  - face_enroll : enregistre le visage d'un membre de la famille (≈ 10 s face à
    la caméra). Lancé par un adulte seulement.
Les profils (empreintes numériques, pas de photo) restent dans core/data/users/,
hors du dépôt. La caméra n'est allumée que le temps de la prise de vue.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _child, _text
from jarvis_core.socle.util.texte import ascii_puis_minuscules

SHOTS = Path.home() / ".local/share/jarvis/shots"
# SFace (vrai modèle de reconnaissance) plutôt que la géométrie Face Mesh : il
# distingue mieux deux sœurs.
os.environ.setdefault("JARVIS_FACE_BACKEND", "opencv")
_cam_lock = threading.Lock()
# Les gestes lisent la caméra en continu : un outil qui veut une photo lève ce
# drapeau, la boucle des gestes rend la caméra, puis la reprend après.
gesture_yield = threading.Event()
_engine: dict[str, Any] = {"e": None}


def _key(name: str) -> str:
    s = ascii_puis_minuscules(name)
    return "".join(c for c in s if c.isalnum())[:30]


def _face():
    if _engine["e"] is None:
        from jarvis_core.vision.face_engine import FaceEngine

        _engine["e"] = FaceEngine()
    return _engine["e"]


class _Camera:
    """Ouvre la caméra le temps d'un `with`, la referme ensuite (le voyant s'éteint)."""

    def __enter__(self):
        from jarvis_core.vision import camera_source

        gesture_yield.set()
        if not _cam_lock.acquire(timeout=5):
            gesture_yield.clear()
            from jarvis_core.brain.voix import cue

            cue("camera_busy")             # « La caméra est utilisée par une autre application. »
            raise RuntimeError("la caméra est occupée")
        try:                               # webcam du PC ou flux du satellite (JARVIS_CAMERA_SOURCE)
            self.cap = camera_source.open_capture(1280, 720)
        except Exception:
            _cam_lock.release()
            gesture_yield.clear()
            raise
        for _ in range(6 if self.cap.local else 0):    # l'exposition automatique se cale (le flux du Pi tourne déjà)
            self.cap.read()
        return self

    def frame(self):
        ok, img = self.cap.read()
        if not ok or img is None:
            raise RuntimeError("la caméra ne renvoie pas d'image")
        return img

    def __exit__(self, *exc):
        self.cap.release()
        _cam_lock.release()
        gesture_yield.clear()


def _source_label() -> str:
    from jarvis_core.vision import camera_source

    return camera_source.label()


def _jpeg(img, q: int = 80) -> bytes:
    import cv2

    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


def _shot(img, box: dict[str, float] | None = None, label: str = "", prefix: str = "cam") -> str:
    """Enregistre l'image pour l'interface (/shot/<nom>.png) ; garde les 6 dernières."""
    import cv2

    img = img.copy()
    if box:
        h, w = img.shape[:2]
        x, y, bw, bh = (int(box.get(k, 0) * s) for k, s in (("x", w), ("y", h), ("w", w), ("h", h)))
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (255, 235, 89), 3)
        if label:
            cv2.putText(img, label, (x, max(28, y - 10)), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 235, 89), 2)
    SHOTS.mkdir(parents=True, exist_ok=True)
    for old in sorted(SHOTS.glob(f"{prefix}-*.png"))[:-5]:
        old.unlink(missing_ok=True)
    name = f"{prefix}-{int(time.time() * 1000)}"
    small = cv2.resize(img, (960, int(img.shape[0] * 960 / img.shape[1])))
    cv2.imwrite(str(SHOTS / f"{name}.png"), small)
    return name


@tool(
    "camera_look",
    "Tes yeux : prend une photo avec la caméra et te la montre. « C'est quoi cet objet ? », « qu'est-ce que je tiens "
    "dans la main ? », « lis ce papier », « combien de doigts ? », « comment je suis habillé ? ». `wait` = secondes "
    "laissées pour présenter l'objet (compte à rebours à l'écran ; 5 par défaut quand on te demande de reconnaître un "
    "objet, 0 pour une photo immédiate). La photo s'affiche dans l'interface ; dis ce que c'est, naturellement, avec "
    "un détail qui montre que tu as vraiment regardé.",
    {"type": "object", "properties": {"question": {"type": "string"}, "wait": {"type": "integer"}}, "additionalProperties": False},
)
async def camera_look(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    from jarvis_core.desktop import gestures_cam as _gc

    live = _gc.LIVE.is_set() and _gc.last_frame[0] is not None        # caméra en direct allumée : rien ne se fige
    wait = max(0, min(int(a.get("wait") or 0), 12))
    for n in range(wait, 0, -1):     # compte à rebours : le temps de présenter l'objet
        if live:
            await asyncio.sleep(1)                                    # la caméra continue de tourner à l'écran
            continue
        ui_hook.show("camera_wait", title="Montrez-moi l'objet", n=n)
        await asyncio.sleep(1)
    if live:
        img = _gc.last_frame[0].copy()
        return {"content": [{"type": "image", "data": base64.b64encode(_jpeg(img, 75)).decode(), "mimeType": "image/jpeg"},
                            {"type": "text", "text": f"image de la caméra en direct à l'instant. Question : {a.get('question') or 'décris'}"}]}

    def grab():
        with _Camera() as cam:
            time.sleep(0.4)
            return cam.frame()

    try:
        img = await asyncio.to_thread(grab)
    except Exception as exc:  # noqa: BLE001
        return _text(f"caméra : {exc}", error=True)
    name = await asyncio.to_thread(_shot, img)
    ui_hook.show("camera_snap", title="Ce que je vois", shot=name, question=str(a.get("question") or ""))
    return {"content": [{"type": "image", "data": base64.b64encode(_jpeg(img, 75)).decode(), "mimeType": "image/jpeg"},
                        {"type": "text", "text": f"photo prise maintenant par {_source_label()}. Question : {a.get('question') or 'décris'}"}]}


def _who() -> dict[str, Any]:
    eng = _face()
    best: dict[str, Any] = {}
    with _Camera() as cam:
        for _ in range(8):           # quelques images : la meilleure l'emporte
            img = cam.frame()
            ev = eng.verify_frame(base64.b64encode(_jpeg(img)).decode())
            if ev.get("type") == "FACE_SUCCESS":
                return {"ev": ev, "img": img}
            if ev.get("reason") == "no_profile":
                return {"ev": ev, "img": img}
            if ev.get("confidence", 0) >= best.get("ev", {}).get("confidence", -1):
                best = {"ev": ev, "img": img}
            time.sleep(0.15)
    return best


async def _seen_face() -> dict[str, Any]:
    """{"ev", "img"} : le meilleur verdict de visage maintenant (caméra en direct si elle tourne, sinon ouverte un instant)."""
    from jarvis_core.desktop import gestures_cam as _gc

    from jarvis_core.socle.securite import critique

    if not (_gc.LIVE.is_set() and _gc.last_frame[0] is not None):
        r = await asyncio.to_thread(_who)
        ev = r.get("ev", {})
        critique.proprietaire_vu(str(ev.get("username") or "") if ev.get("type") == "FACE_SUCCESS" else None)
        return r

    def live() -> dict[str, Any]:
        eng, best = _face(), {}
        for _ in range(8):
            img = _gc.last_frame[0]
            if img is None:
                break
            ev = eng.verify_frame(base64.b64encode(_jpeg(img)).decode())
            if ev.get("type") == "FACE_SUCCESS" or ev.get("reason") == "no_profile":
                return {"ev": ev, "img": img}
            if ev.get("confidence", 0) >= best.get("ev", {}).get("confidence", -1):
                best = {"ev": ev, "img": img}
            time.sleep(0.25)
        return best

    r = await asyncio.to_thread(live)
    ev = r.get("ev", {})
    critique.proprietaire_vu(str(ev.get("username") or "") if ev.get("type") == "FACE_SUCCESS" else None)
    return r


@tool(
    "who_is_there",
    "Reconnaît qui est devant la caméra (visages enregistrés de la famille) et le déclare comme interlocuteur : les "
    "règles adaptées (enfant, adulte) s'appliquent aussitôt. « Qui suis-je ? », « tu me reconnais ? », et au début "
    "d'une séance quand tu ne sais pas qui parle. Visage inconnu → propose face_enroll (à un adulte).",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def who_is_there(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.config import foyer
    from jarvis_core.modules.famille.personas import personas
    from jarvis_core.socle.util import ui_hook

    from jarvis_core.desktop import gestures_cam as _gc

    live = _gc.LIVE.is_set() and _gc.last_frame[0] is not None

    def _who_live() -> dict[str, Any]:
        eng, best = _face(), {}
        for _ in range(8):
            img = _gc.last_frame[0]
            if img is None:
                break
            ev = eng.verify_frame(base64.b64encode(_jpeg(img)).decode())
            if ev.get("type") == "FACE_SUCCESS" or ev.get("reason") == "no_profile":
                return {"ev": ev, "img": img}
            if ev.get("confidence", 0) >= best.get("ev", {}).get("confidence", -1):
                best = {"ev": ev, "img": img}
            time.sleep(0.25)
        return best

    try:
        r = await asyncio.to_thread(_who_live if live else _who)
    except Exception as exc:  # noqa: BLE001
        return _text(f"caméra : {exc}", error=True)
    ev, img = r.get("ev", {}), r.get("img")
    ok = ev.get("type") == "FACE_SUCCESS"
    name = str(ev.get("username") or "") if ok else ""
    from jarvis_core.socle.securite import critique

    critique.visage_vu(name or None, visage_trouve=bool(ev.get("face_found")))   # ouvre (ou referme) la fenêtre critique
    if ok:
        is_owner = _key(name) == _key(foyer.owner())
        personas.set_speaker(None if is_owner else name)
    label = name or ("visage inconnu" if ev.get("face_found") else "")
    scene = ""
    if (ok and is_owner) or (not ok and ev.get("face_found")):
        from jarvis_core.modules.corps.soi import presentation

        if presentation._tour.pop("camera_scene", False):        # étape caméra du brief : la scène d'entrée est jouée À COUP SÛR
            from jarvis_core.socle.config.foyer import fill
            from jarvis_core.socle.langue.lang import tr

            try:
                if ui_hook.say is not None:
                    await ui_hook.say(fill(tr(
                        "Oh, merde… c'est encore lui. Mon concepteur. Salut, connard. Tu m'as vraiment mis dans la merde jusqu'au cou "
                        "avec tes folies… et tu continues. À tout à l'heure %OWNER%, laisse-moi finir ce brief, et on parlera de mon argent.",
                        "Oh, damn… it's him again. My creator. Hey, you old fool. You've really dropped me in it up to my neck with "
                        "your follies… and you keep going. See you later, %OWNER%. Let me finish this brief, and we'll talk about my money.")))
                scene = " La scène d'entrée vient d'être jouée à voix haute par le système : NE LA RÉPÈTE PAS, enchaîne directement."
            except Exception:  # noqa: BLE001
                pass
    if live:        # le flux en direct reste à l'écran (il bouge) ; le résultat s'affiche à côté
        ui_hook.show("camera_live", objets=list(_gc.live_seen), face={"name": name, "known": ok, "face_found": bool(ev.get("face_found")),
                     "confidence": round(float(ev.get("confidence") or 0), 2)})
    else:
        shot = await asyncio.to_thread(_shot, img, ev.get("box"), label) if img is not None else ""
        ui_hook.show("face", title="Reconnaissance", shot=shot, name=name, known=ok,
                     confidence=round(float(ev.get("confidence") or 0), 2), face_found=bool(ev.get("face_found")),
                     profiles=_profiles())
    if ok:
        return _text(f"c'est {name} (confiance {ev.get('confidence', 0):.2f}) — interlocuteur mis à jour.{scene}")
    if scene:
        return _text("un visage est là (non enregistré)." + scene)
    if ev.get("reason") == "no_profile":
        return _text("aucun visage enregistré pour l'instant : propose d'enregistrer la famille (face_enroll, par un adulte)")
    if not ev.get("face_found"):
        return _text("je ne vois pas de visage : demande de se placer face à la caméra, bien éclairé")
    return _text("visage non reconnu : ce n'est peut-être pas quelqu'un d'enregistré (propose face_enroll)")


def _profiles() -> list[str]:
    from jarvis_core.auth.db import default_data_dir

    root = default_data_dir() / "users"
    out = []
    for d in sorted(root.glob("*/face_profile")) if root.is_dir() else []:
        try:
            data = json.loads(d.read_text(encoding="utf-8"))
            if data.get("algo") == _face()._algo:
                out.append(str(data.get("username") or d.parent.name))
        except Exception:  # noqa: BLE001
            continue
    return out


def _enroll(uid: str, name: str, push) -> dict[str, Any]:
    eng = _face()
    eng.enroll_begin(uid, name)
    last: dict[str, Any] = {}
    t0 = time.time()
    with _Camera() as cam:
        while time.time() - t0 < 25:
            img = cam.frame()
            ev = eng.enroll_add_frame(uid, base64.b64encode(_jpeg(img)).decode(), username=name)
            last = ev
            if ev.get("face_found") and int(ev.get("samples", 0)) % 2 == 0:
                push(ev, img)
            if ev.get("type") == "FACE_SUCCESS":
                break
            time.sleep(0.35)    # laisse la tête bouger un peu entre deux échantillons
    res = eng.enroll_commit(uid, name)
    res.setdefault("samples", last.get("samples", 0))
    return res


def _resolve(raw: str) -> tuple[str, dict[str, Any], bool]:
    """(prénom affiché, fiche personas, est-ce le propriétaire) pour un prénom dit."""
    from jarvis_core.socle.config import foyer
    from jarvis_core.modules.famille.personas import personas

    pk = personas.find_person(raw)
    person = personas.people().get(pk, {}) if pk else {}
    owner = _key(raw) == _key(foyer.owner())
    return person.get("name") or (foyer.owner() if owner else raw), person, owner


async def _capture_voice(name: str, person: dict[str, Any], owner: bool, *, replace: bool, seconds: float = 30.0) -> str:
    """Enregistre la voix de `name` sur le micro du Core, liée à son visage (même identifiant). → phrase de résultat."""
    from jarvis_core.voice import speaker_id
    from jarvis_core.socle.util import ui_hook
    from jarvis_core.socle.util._proc import ADULT_AGE

    embedder = await asyncio.to_thread(speaker_id.load_embedder)
    if embedder is None:
        raise RuntimeError(f"moteur d'empreinte vocale absent ({speaker_id.model_path()})")
    store = speaker_id.ProfileStore()
    if replace:
        store.remove(name)
    if ui_hook.say is not None:                                 # l'outil donne lui-même le top départ, puis se tait
        await ui_hook.say(f"Maintenant votre voix, {name} : parlez naturellement pendant {seconds:.0f} secondes.")
    for _ in range(150):                                        # la consigne doit être finie avant d'écouter
        if ui_hook.playing is None or not ui_hook.playing():
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.4)
    ui_hook.show("notice", text=f"Empreinte vocale : j'écoute {name} pendant {seconds:.0f} secondes…")
    pcm = await speaker_id.capture_from_core(seconds)
    if not len(pcm):
        raise RuntimeError("le micro du Core ne répond pas")
    role = "enfant" if int(person.get("age") or 99) < ADULT_AGE else "adulte"
    try:
        prof = await asyncio.to_thread(speaker_id.enroll, name, [pcm], embedder, store, role=role, owner=owner, face=_key(name))
    finally:
        del pcm
    speaker_id.reload_identifier()
    ui_hook.show("notice", text=f"Visage et voix de {name} enregistrés ({prof.samples} segments de voix)")
    return f"voix de {name} enregistrée avec son visage ({prof.samples} segments, aucun audio gardé)"


@tool(
    "face_enroll",
    "Enregistre une personne de la famille, propriétaire compris (`name` = son prénom) : son VISAGE puis, dans la foulée, sa "
    "VOIX — les deux liés. Ensuite tu la reconnais à la caméra ET à la voix. « apprends mon visage », « enregistre-moi », "
    "« enregistre ma voix » pour quelqu'un sans visage enregistré, « enregistre ma fille ». Il faut l'accord du propriétaire : le "
    "premier appel te le dit, demande-le puis rappelle l'outil après son oui. AVANT d'appeler : explique de se mettre face à "
    "la caméra, à un mètre, bien éclairé, et de tourner doucement la tête (une dizaine de secondes) ; c'est l'outil qui dit "
    "ensuite « maintenant votre voix » et écoute 30 secondes. Réservé aux adultes (un enfant demande à papa ou maman).",
    {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False},
)
async def face_enroll(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.securite import owner_gate
    from jarvis_core.socle.util import ui_hook

    if _child():
        return _text("c'est un enfant qui parle : l'enregistrement se fait avec papa ou maman.", error=True)
    name, person, owner = _resolve(str(a.get("name") or "").strip())
    uid = _key(name)
    if not uid:
        return _text("prénom manquant", error=True)
    if _key(name) in {_key(p) for p in _profiles()}:
        # Déjà enregistré : seul le même visage peut se réenregistrer (sinon n'importe qui deviendrait « Samir »).
        try:
            ev = (await _seen_face()).get("ev", {})
        except Exception as exc:  # noqa: BLE001
            return _text(f"caméra : {exc}", error=True)
        if not (ev.get("type") == "FACE_SUCCESS" and _key(str(ev.get("username") or "")) == _key(name)):
            return _text(f"{name} a déjà un visage enregistré et je ne le reconnais pas devant la caméra : seul {name} peut "
                         "refaire le sien, face à la caméra. Pour sa voix seule : voice_enroll.")
    from jarvis_core.socle.securite import critique

    # Action critique (ce visage et cette voix ouvriront les actions critiques) : visage du propriétaire + son accord.
    # Tant que le propriétaire n'a AUCUN visage enregistré (première installation), son accord vocal seul suffit.
    gate = critique.exiger if critique.visage_enregistre() else owner_gate.require
    if refus := gate("face_enroll", uid, what=f"l'enregistrement du visage et de la voix de {name}"):
        return _text(refus)
    loop = asyncio.get_running_loop()
    last_push = {"t": 0.0}

    def push(ev, img):
        if time.time() - last_push["t"] < 1.2:
            return
        last_push["t"] = time.time()
        shot = _shot(img, ev.get("box"), name)
        loop.call_soon_threadsafe(lambda: ui_hook.show("face_enroll", title=f"Visage de {name}", shot=shot, name=name,
                                                        samples=ev.get("samples", 0), needed=ev.get("needed", 8)))

    ui_hook.show("face_enroll", title=f"Visage de {name}", name=name, samples=0, needed=8)
    try:
        res = await asyncio.to_thread(_enroll, uid, name, push)
    except Exception as exc:  # noqa: BLE001
        return _text(f"caméra : {exc}", error=True)
    if not res.get("ok"):
        return _text(f"enregistrement incomplet ({res.get('error')}) : demande de se rapprocher, face à la lumière, et recommence")
    ui_hook.show("face_enroll", title=f"Visage de {name}", name=name, samples=res.get("samples", 8), needed=8, done=True,
                 profiles=_profiles())
    try:
        voice = await _capture_voice(name, person, owner, replace=True)
    except Exception as exc:  # noqa: BLE001
        return _text(f"visage de {name} enregistré, mais PAS sa voix ({exc}) : propose voice_enroll pour la refaire")
    return _text(f"visage de {name} enregistré, puis {voice} — dis-le en une phrase.")


@tool(
    "voice_enroll",
    "Refait la VOIX d'une personne dont le VISAGE est déjà enregistré (`name` = son prénom) : « recommence ma voix », "
    "« refais la voix de ma fille », profil vocal raté. La personne doit être DEVANT LA CAMÉRA : son visage prouve qui elle est, "
    "la voix est liée à ce visage. Pas de visage enregistré → face_enroll (visage + voix). C'est l'outil qui dit « maintenant "
    "votre voix » puis écoute 30 secondes : n'annonce rien de plus. Aucun audio gardé.",
    {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False},
)
async def voice_enroll(a: dict[str, Any]) -> dict[str, Any]:
    if _child():
        return _text("c'est un enfant qui parle : l'enregistrement d'une voix se fait avec papa ou maman.", error=True)
    name, person, owner = _resolve(str(a.get("name") or "").strip())
    if not _key(name):
        return _text("prénom manquant", error=True)
    if name not in _profiles() and _key(name) not in {_key(p) for p in _profiles()}:
        return _text(f"le visage de {name} n'est pas enregistré : utilise face_enroll, qui enregistre le visage puis la voix.")
    try:
        r = await _seen_face()
    except Exception as exc:  # noqa: BLE001
        return _text(f"caméra : {exc}", error=True)
    ev = r.get("ev", {})
    seen = str(ev.get("username") or "") if ev.get("type") == "FACE_SUCCESS" else ""
    if _key(seen) != _key(name):
        who = f"je vois {seen}" if seen else ("je vois un visage que je ne reconnais pas" if ev.get("face_found")
                                              else "je ne vois personne")
        return _text(f"{who} : {name} doit se placer face à la caméra pour refaire sa voix (le visage prouve que c'est bien "
                     "{name}). Dis-le-lui, puis rappelle l'outil.".replace("{name}", name))
    from jarvis_core.socle.securite import owner_gate                      # le bon visage, puis l'accord du propriétaire (CDC §5.3)

    if refus := owner_gate.require("voice_enroll", _key(name), what=f"le réenregistrement de la voix de {name}"):
        return _text(refus)
    try:
        voice = await _capture_voice(name, person, owner, replace=True)
    except Exception as exc:  # noqa: BLE001
        return _text(f"voix non enregistrée : {exc} — demande de parler plus longtemps, plus près du micro, et recommence")
    return _text(f"{voice} — dis-le en une phrase.")


@tool(
    "camera_live",
    "La caméra EN DIRECT dans l'interface : l'image en continu, chaque objet pris dans un cadre holographique avec son "
    "nom ; quand on montre un nouvel objet, tu le nommes aussitôt (tout seul, sans appel). « Montre-moi la caméra », "
    "« allume la caméra et reconnais les objets », « mode reconnaissance », « je vais te montrer des objets ». Le Core "
    "garde la caméra (gestes) : la page ne peut pas l'ouvrir elle-même. `on` false pour l'éteindre "
    "(« arrête la caméra »). Elle s'éteint seule après 10 minutes. Pour un objet que le cadre ne connaît pas, ou pour "
    "un détail (marque, texte), utilise camera_look.",
    {"type": "object", "properties": {"on": {"type": "boolean"}}, "additionalProperties": False},
)
async def camera_live(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.desktop import gestures_cam
    from jarvis_core.socle.util import ui_hook

    on = a.get("on", True) is not False
    if on and not gestures_cam.OBJ_MODEL.exists():
        return _text("détecteur d'objets absent (efficientdet_lite0.tflite)", error=True)
    gestures_cam.live(on)
    if on:
        ui_hook.show("camera_live", objets=[], start=True)
        return _text("caméra en direct allumée : invite à montrer des objets un par un ; tu les nommeras toi-même au fil de l'eau")
    seen = list(gestures_cam.live_seen)
    ui_hook.show("camera_live", objets=seen, done=True)
    return _text(f"caméra en direct éteinte · objets vus : {', '.join(seen) or 'aucun'}")


@tool(
    "object_focus",
    "Gros plan sur l'objet en focus (carré jaune) de la caméra en direct : te montre l'objet recadré pour que tu "
    "dises précisément ce que c'est (le détecteur ne connaît que 80 objets courants et peut se tromper).",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def object_focus(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.desktop import gestures_cam as gc

    f = dict(gc.focus)
    img = f.get("frame")
    if img is None:
        return _text("rien en focus : la caméra en direct n'est pas allumée (camera_live) ou aucun objet n'est montré", error=True)
    h, w = img.shape[:2]
    if f.get("box"):
        x, y, bw, bh = f["box"]
        m = int(max(bw, bh) * 0.25)
        img = img[max(0, y - m):min(h, y + bh + m), max(0, x - m):min(w, x + bw + m)]
    import cv2

    img = cv2.flip(img, 1)
    # Recadré sur l'objet (cadre jaune) : « obj- » reste affichable pendant le brief ; l'image entière (« cam- ») est masquée.
    if f.get("box"):
        img = img.copy()
        cv2.rectangle(img, (2, 2), (img.shape[1] - 3, img.shape[0] - 3), (255, 235, 89), 4)
    gc.focus["shot"] = await asyncio.to_thread(_shot, img, None, "", "obj" if f.get("box") else "cam")
    label = gc._FR.get(f.get("label") or "", f.get("label") or "?")
    return {"content": [{"type": "image", "data": base64.b64encode(_jpeg(img, 85)).decode(), "mimeType": "image/jpeg"},
                        {"type": "text", "text": f"gros plan de l'objet montré · le détecteur pense : {label}"}]}


@tool(
    "camera_scan",
    "Scanne toute la surface vue par la caméra (« scanne la table », « qu'est-ce qu'il y a sur mon bureau », "
    "« encadre tout ce que tu vois ») : une ligne de balayage parcourt l'image, et tu reçois l'image entière. "
    "Repère CHAQUE objet distinct (même petits ou inhabituels) et appelle AUSSITÔT scan_boxes avec, pour chacun, son nom "
    "court en français, sa boîte [x0, y0, x1, y1] en fractions de l'image (0 = gauche / haut, 1 = droite / bas) et un "
    "détail court. Les objets sont annoncés un par un pendant l'affichage : ensuite, conclus en une seule phrase.",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def camera_scan(_: dict[str, Any]) -> dict[str, Any]:
    import cv2

    from jarvis_core.desktop import gestures_cam as gc
    from jarvis_core.socle.util import ui_hook

    if not gc.LIVE.is_set():
        gc.live(True)
        await asyncio.sleep(1.5)
    gc.scan.update(active=True, t0=time.monotonic(), boxes=[])
    ui_hook.show("camera_live", objets=list(gc.live_seen), scan=True, analyse_t=time.time())
    await asyncio.sleep(1.6)                         # le temps d'un balayage complet à l'écran
    img = gc.last_frame[0]
    if img is None:
        gc.scan["active"] = False
        return _text("pas d'image de la caméra", error=True)
    view = cv2.flip(img, 1)
    return {"content": [{"type": "image", "data": base64.b64encode(_jpeg(view, 90)).decode(), "mimeType": "image/jpeg"},
                        {"type": "text", "text": f"image entière ({view.shape[1]}×{view.shape[0]}), telle qu'affichée. "
                                                 "Appelle maintenant scan_boxes avec chaque objet et sa boîte en fractions."}]}


@tool(
    "scan_boxes",
    "Après camera_scan : les objets repérés, chacun encadré à l'écran. `objets` = liste de {nom, box: [x0, y0, x1, y1] "
    "en fractions 0-1, detail}.",
    {"type": "object", "properties": {"objets": {"type": "array", "items": {"type": "object", "properties": {
        "nom": {"type": "string"}, "box": {"type": "array", "items": {"type": "number"}}, "detail": {"type": "string"}},
        "required": ["nom", "box"]}}}, "required": ["objets"], "additionalProperties": False},
)
async def scan_boxes(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.desktop import gestures_cam as gc
    from jarvis_core.socle.util import ui_hook

    import cv2

    objs = [o for o in (a.get("objets") or []) if isinstance(o.get("box"), list) and len(o["box"]) == 4][:20]
    raw = gc.last_frame[0]
    view = cv2.flip(raw, 1) if raw is not None else None
    gc.scan["boxes"] = []
    inv: list[dict[str, Any]] = []
    for o in objs:                                   # chaque objet : son cadre, puis sa vignette empilée à droite
        gc.scan["boxes"].append(o)
        item = {"nom": o["nom"], "detail": o.get("detail", ""), "shot": ""}
        if view is not None:
            h, w = view.shape[:2]
            x0, y0, x1, y1 = (float(v) for v in o["box"])
            if max(x0, y0, x1, y1) > 1.5:
                x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
            mx, my = (x1 - x0) * 0.12, (y1 - y0) * 0.12
            X0, Y0 = int(max(0, x0 - mx) * w), int(max(0, y0 - my) * h)
            X1, Y1 = int(min(1, x1 + mx) * w), int(min(1, y1 + my) * h)
            if X1 - X0 > 8 and Y1 - Y0 > 8:
                crop = view[Y0:Y1, X0:X1].copy()
                cv2.rectangle(crop, (1, 1), (crop.shape[1] - 2, crop.shape[0] - 2), (255, 235, 89), 3)   # le cadre jaune de la détection
                SHOTS.mkdir(parents=True, exist_ok=True)
                name = f"scan-{int(time.time() * 1000)}"
                big = cv2.resize(crop, (240, int(crop.shape[0] * 240 / crop.shape[1]))) if crop.shape[1] < 240 else crop
                cv2.imwrite(str(SHOTS / f"{name}.png"), big)
                item["shot"] = name
        item["ok"] = False
        inv.append(item)
        ui_hook.show("camera_live", objets=list(gc.live_seen), inventaire=list(inv), scanning=True)   # vignette + barre
        await asyncio.sleep(0.9 + min(1.2, len(str(o.get("detail", ""))) / 60))   # plus l'objet est riche, plus l'analyse dure
        item["ok"] = True
        ui_hook.show("camera_live", objets=list(gc.live_seen), inventaire=list(inv), scanning=True)   # 100 % : identifié
        if ui_hook.say is not None:
            try:
                await ui_hook.say(_announce(len(inv), str(o["nom"]), str(o.get("detail") or "")))
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.6)
    for old in sorted(SHOTS.glob("scan-*.png"))[:-40]:
        old.unlink(missing_ok=True)
    gc.scan["active"] = False
    ui_hook.show("camera_live", objets=list(gc.live_seen), inventaire=inv)
    where = await asyncio.to_thread(_remember_inventory, inv)
    return _text(f"{len(objs)} objets encadrés, annoncés un par un et gardés en mémoire ({where}). Ne répète pas la "
                 "liste : conclus en une phrase.")


def _announce(n: int, name: str, detail: str) -> str:
    """Une vraie phrase française (« Numéro 3 : un briquet orange. ») : sur un mot seul, la voix
    devine mal la langue et prend un accent."""
    from jarvis_core.socle.langue.lang import english

    if english():
        return f"Number {n}: {name}."
    nums = ["un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze"]
    what = detail if detail and name.lower().split()[0] in detail.lower() else name
    return f"Numéro {nums[n - 1] if n <= len(nums) else n} : {what}."


INVENTORY = Path.home() / ".local/state/jarvis/inventaire.json"


def _remember_inventory(inv: list[dict[str, Any]]) -> str:
    """Mémoire : dernier inventaire (JSON, relu par camera_memory) + note Obsidian datée."""
    from datetime import datetime

    INVENTORY.parent.mkdir(parents=True, exist_ok=True)
    INVENTORY.write_text(json.dumps({"quand": datetime.now().isoformat(timespec="minutes"),
                                     "objets": [{"nom": o["nom"], "detail": o.get("detail", "")} for o in inv]},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        from jarvis_core.modules.memoire.memoire.notes_tools import _vault

        v = _vault()
        if v and v.is_dir():
            f = v / "Jarvis" / "Inventaires" / f"{datetime.now():%Y-%m-%d %Hh%M}.md"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(f"# Inventaire caméra — {datetime.now():%d/%m/%Y %H:%M}\n\n"
                         + "\n".join(f"{i + 1}. **{o['nom']}** — {o.get('detail', '')}" for i, o in enumerate(inv)) + "\n",
                         encoding="utf-8")
            return "note Obsidian"
    except Exception:  # noqa: BLE001
        pass
    return "mémoire locale"


@tool(
    "camera_memory",
    "Le dernier inventaire fait par la caméra (« qu'est-ce que tu as vu sur mon bureau ? », « tu te souviens de ce "
    "qu'il y avait sur la table ? »).",
    {"type": "object", "properties": {}, "additionalProperties": False},
)
async def camera_memory(_: dict[str, Any]) -> dict[str, Any]:
    if not INVENTORY.exists():
        return _text("aucun inventaire en mémoire : propose un scan (camera_scan)")
    return _text(INVENTORY.read_text(encoding="utf-8"))


CAMERA_TOOLS = [camera_look, who_is_there, face_enroll, voice_enroll, camera_live, object_focus, camera_scan, scan_boxes, camera_memory]

__all__ = ["CAMERA_TOOLS"]
