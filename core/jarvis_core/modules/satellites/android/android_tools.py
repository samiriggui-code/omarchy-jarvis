"""Les appareils Android par ADB (2/11) : d'abord la tablette murale, une Samsung SM-T550 (Android 7.1.1, 768×1024).

Repris de Cindy (`packages/lizi-mcps/src/android/`), réécrit ici au style de Jarvis. Un seul outil, `android`, et une
LISTE FERMÉE d'actions ; chaque commande envoyée à l'appareil est construite ici à partir de paramètres validés :
  - lecture : appareils (`adb devices`), etat (modèle, version, écran allumé, appli au premier plan, batterie, taille de
    l'écran), applis (paquets installés par l'utilisateur, pour savoir quoi lancer), capture (montrée dans l'interface
    par une fenêtre image et rendue au cerveau ; gardée en mémoire seulement, JAMAIS écrite sur le disque) ;
  - action : lancer (un paquet INSTALLÉ, par son lanceur), toucher, glisser, taper (texte ASCII), touche (retour,
    accueil…). Refusées quand un enfant parle (ou pendant un dialogue avec une autre IA).
JAMAIS : installer ou désinstaller une appli, `adb shell` libre, effacer des données, redémarrer l'appareil, réglages.
JAMAIS de geste sur une télé Android (ro.build.characteristics contient « tv ») : les télés passent par tv_app,
plex_play et freebox (Home Assistant), qui savent où elles en sont ; un geste à côté les contredirait.

Binaire : `JARVIS_ADB`, sinon /usr/bin/adb (le client : `connexions/adb/client.py`). Le journal ne garde que l'action, jamais le texte tapé.
La préparation de la tablette en écran mural (écran allumé en charge, navigateur plein écran) : omarchy/bin/jarvis-tablette-kiosque.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import re
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.connexions.adb.client import _adb
from jarvis_core.socle.util._proc import _child, _text

logger = logging.getLogger("jarvis.brain.android")

LECTURES = ("appareils", "etat", "applis", "capture")
GESTES = ("lancer", "toucher", "glisser", "taper", "touche")
ACTIONS = LECTURES + GESTES
TOUCHES = {
    "retour": "KEYCODE_BACK", "accueil": "KEYCODE_HOME", "applis_recentes": "KEYCODE_APP_SWITCH",
    "entree": "KEYCODE_ENTER", "effacer": "KEYCODE_DEL", "reveil": "KEYCODE_WAKEUP", "veille": "KEYCODE_SLEEP",
    "volume_plus": "KEYCODE_VOLUME_UP", "volume_moins": "KEYCODE_VOLUME_DOWN",
}
TEXTE_MAX = 500
_SERIE = re.compile(r"^[A-Za-z0-9._:\-]{1,64}$")
_PAQUET = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")
_TEXTE = re.compile(r"^[\x20-\x7e]+$")          # `input text` d'Android 7 ne sait pas taper les accents

# Les seules lectures envoyées à l'appareil : des constantes, sans aucun paramètre venu du modèle.
_ETAT = {
    "modele": "getprop ro.product.model",
    "fabricant": "getprop ro.product.manufacturer",
    "version": "getprop ro.build.version.release",
    "sdk": "getprop ro.build.version.sdk",
    "genre": "getprop ro.build.characteristics",
    "ecran": "dumpsys power | grep -E 'mWakefulness=|Display Power: state='",
    "premier_plan": "dumpsys window windows | grep -E 'mCurrentFocus|mFocusedApp'",
    "batterie": "dumpsys battery",
    "taille": "wm size",
}


async def _shell(serie: str, commande: str, timeout: float = 15.0) -> tuple[int, str]:
    code, out = await _adb("shell", commande, serie=serie, timeout=timeout)
    return code, out.decode(errors="replace").strip()


def _guillemets(s: str) -> str:
    """Une chaîne entre apostrophes pour le shell de l'appareil : rien n'y est interprété."""
    return "'" + s.replace("'", "'\\''") + "'"


async def appareils() -> list[dict[str, str]]:
    """[{serie, etat, modele?}] d'après `adb devices -l`."""
    code, out = await _adb("devices", "-l")
    if code != 0:
        raise RuntimeError(out.decode(errors="replace").strip()[:200] or f"adb a échoué ({code})")
    liste = []
    for ligne in out.decode(errors="replace").splitlines()[1:]:
        parts = ligne.split()
        if len(parts) >= 2 and _SERIE.match(parts[0]):
            d = {"serie": parts[0], "etat": parts[1]}
            for p in parts[2:]:
                if p.startswith("model:"):
                    d["modele"] = p.split(":", 1)[1].replace("_", " ")
            liste.append(d)
    return liste


async def _cible(demande: str) -> tuple[str, str]:
    """(série, refus). Sans `appareil` : le seul appareil branché ; un appareil doit être listé ET autorisé."""
    try:
        liste = await appareils()
    except RuntimeError as exc:
        return "", f"adb : {exc}"
    prets = [d for d in liste if d["etat"] == "device"]
    demande = str(demande or "").strip()
    if demande:
        if not _SERIE.match(demande):
            return "", "numéro d'appareil invalide"
        d = next((d for d in liste if d["serie"] == demande or d.get("modele", "").lower() == demande.lower()), None)
        if d is None:
            return "", f"appareil « {demande} » absent de adb devices (branché ? débogage USB autorisé ?)"
        if d["etat"] != "device":
            return "", (f"appareil {d['serie']} : état « {d['etat']} »" + (" — accepte l'empreinte du PC sur la tablette"
                                                                         if d["etat"] == "unauthorized" else ""))
        return d["serie"], ""
    if len(prets) == 1:
        return prets[0]["serie"], ""
    if not prets:
        return "", "aucun appareil Android prêt (adb devices est vide ou non autorisé)"
    return "", "plusieurs appareils : précise `appareil` (" + ", ".join(d["serie"] for d in prets) + ")"


def _premier_plan(texte: str) -> str:
    m = re.search(r"([A-Za-z][\w.]+)/([\w.$]+)", texte or "")
    return m.group(1) if m else ""


def _batterie(texte: str) -> dict[str, Any]:
    v = dict(re.findall(r"^\s*([A-Za-z ]+):\s*(\S+)\s*$", texte or "", re.M))
    secteur = any(v.get(k) == "true" for k in ("AC powered", "USB powered", "Wireless powered"))
    niveau = int(v["level"]) if v.get("level", "").isdigit() else None
    return {"niveau": niveau, "en_charge": secteur}


async def etat(serie: str) -> dict[str, Any]:
    r: dict[str, str] = {}
    for cle, cmd in _ETAT.items():
        _, r[cle] = await _shell(serie, cmd)
    ecran = r["ecran"]
    allume = None
    if ecran:
        allume = "Awake" in ecran or "state=ON" in ecran
    taille = re.search(r"(\d+)x(\d+)", r["taille"])
    return {"appareil": serie, "modele": f"{r['fabricant']} {r['modele']}".strip(), "android": r["version"],
            "sdk": r["sdk"], "television": "tv" in r["genre"].lower(), "ecran_allume": allume,
            "premier_plan": _premier_plan(r["premier_plan"]), "batterie": _batterie(r["batterie"]),
            "ecran": f"{taille.group(1)}×{taille.group(2)}" if taille else ""}


async def _dimensions(serie: str) -> tuple[int, int]:
    _, t = await _shell(serie, "wm size")
    m = re.findall(r"(\d+)x(\d+)", t)
    return (int(m[-1][0]), int(m[-1][1])) if m else (4096, 4096)


def _entier(a: dict[str, Any], cle: str) -> int | None:
    try:
        return int(a.get(cle))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


async def commande_geste(serie: str, a: dict[str, Any]) -> tuple[str, str]:
    """(commande pour l'appareil, refus). La commande est entièrement construite ici, paramètres validés."""
    action = a["action"]
    if action == "lancer":
        paquet = str(a.get("paquet") or "").strip()
        if not _PAQUET.match(paquet):
            return "", "nom de paquet invalide (ex. com.android.chrome) : android applis pour la liste"
        _, chemin = await _shell(serie, f"pm path {paquet}")
        if not chemin.startswith("package:"):
            return "", f"{paquet} n'est pas installé sur l'appareil (je n'installe jamais d'appli)"
        return f"monkey -p {paquet} -c android.intent.category.LAUNCHER 1", ""
    if action == "touche":
        nom = str(a.get("touche") or "").strip().lower()
        if nom not in TOUCHES:
            return "", "touche inconnue : " + ", ".join(TOUCHES)
        return f"input keyevent {TOUCHES[nom]}", ""
    if action == "taper":
        texte = str(a.get("texte") or "")
        if not texte or len(texte) > TEXTE_MAX:
            return "", f"texte vide ou trop long ({TEXTE_MAX} caractères au plus)"
        if not _TEXTE.match(texte):
            return "", "seuls les caractères ASCII se tapent par ADB sur Android 7 (pas d'accents, d'emoji ni de retour à la ligne)"
        return "input text " + _guillemets(texte.replace(" ", "%s")), ""
    larg, haut = await _dimensions(serie)
    if action == "toucher":
        x, y = _entier(a, "x"), _entier(a, "y")
        if x is None or y is None or not (0 <= x < larg and 0 <= y < haut):
            return "", f"x et y dans l'écran ({larg}×{haut} pixels)"
        return f"input tap {x} {y}", ""
    if action == "glisser":
        pts = [_entier(a, k) for k in ("x", "y", "x2", "y2")]
        if any(p is None for p in pts) or not all(0 <= pts[i] < (larg if i % 2 == 0 else haut) for i in range(4)):  # type: ignore[operator]
            return "", f"x, y, x2, y2 dans l'écran ({larg}×{haut} pixels)"
        duree = max(50, min(_entier(a, "duree_ms") or 300, 3000))
        return "input swipe " + " ".join(str(p) for p in pts) + f" {duree}", ""
    return "", "action inconnue"


async def capture(serie: str) -> bytes:
    """L'écran en PNG, en mémoire : rien n'est écrit, ni sur le PC ni sur l'appareil."""
    code, png = await _adb("exec-out", "screencap", "-p", serie=serie, timeout=20)
    if code != 0 or not png.startswith(b"\x89PNG"):
        raise RuntimeError(png[:200].decode(errors="replace").strip() or "capture vide")
    return png


def _jpeg(png: bytes) -> tuple[bytes, str]:
    try:
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(png)).convert("RGB")
        img.thumbnail((1024, 1024))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        return buf.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001 — sans Pillow, le PNG tel quel
        return png, "image/png"


@tool(
    "android",
    "Les appareils Android branchés à ce PC par ADB, d'abord la TABLETTE MURALE (Samsung SM-T550, Android 7.1.1, "
    "768×1024). action : appareils (adb devices) ; etat (modèle, version, écran allumé, appli au premier plan, "
    "batterie) ; applis (paquets installés, pour savoir quoi lancer) ; capture (son écran, montré dans l'interface et "
    "rendu en image pour que tu le voies ; jamais gardé) ; lancer `paquet` (une appli déjà installée) ; toucher `x` `y` ; "
    "glisser `x` `y` → `x2` `y2` (`duree_ms`) ; taper `texte` (ASCII seulement, dans le champ actif) ; touche "
    "(retour, accueil, applis_recentes, entree, effacer, reveil, veille, volume_plus, volume_moins). `appareil` = son "
    "numéro (adb devices), facultatif s'il n'y en a qu'un. Regarde (capture) avant de toucher, et après pour vérifier. "
    "Liste FERMÉE : jamais d'installation ni de désinstallation d'appli, jamais de commande libre. Les TÉLÉS ne passent "
    "pas par ici : tv_app, plex_play et freebox les pilotent (un geste ADB à côté les contredirait), android refuse "
    "tout geste sur une télé Android. Gestes refusés quand un enfant parle.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": list(ACTIONS)},
        "appareil": {"type": "string"}, "paquet": {"type": "string"},
        "x": {"type": "integer", "minimum": 0}, "y": {"type": "integer", "minimum": 0},
        "x2": {"type": "integer", "minimum": 0}, "y2": {"type": "integer", "minimum": 0},
        "duree_ms": {"type": "integer", "minimum": 50, "maximum": 3000},
        "texte": {"type": "string", "maxLength": TEXTE_MAX}, "touche": {"type": "string", "enum": list(TOUCHES)}},
     "required": ["action"], "additionalProperties": False},
)
async def android(a: dict[str, Any]) -> dict[str, Any]:
    action = str(a.get("action") or "")
    if action not in ACTIONS:
        return _text("action inconnue : " + ", ".join(ACTIONS), error=True)
    if action in GESTES and _child():
        return _text("c'est un enfant qui parle : la tablette se pilote avec papa ou maman.", error=True)
    logger.info("android · %s", action)
    if action == "appareils":
        try:
            liste = await appareils()
        except RuntimeError as exc:
            return _text(f"adb : {exc}", error=True)
        if not liste:
            return _text("aucun appareil Android vu par adb (câble, débogage USB, ou adb connect pour le Wi-Fi)")
        return _text("; ".join(f"{d['serie']} : {d['etat']}" + (f" ({d['modele']})" if d.get("modele") else "")
                               for d in liste))
    serie, refus = await _cible(str(a.get("appareil") or ""))
    if refus:
        return _text(refus, error=True)
    if action == "etat":
        import json

        return _text(json.dumps(await etat(serie), ensure_ascii=False))
    if action == "applis":
        code, out = await _shell(serie, "pm list packages -3")
        paquets = sorted(l.split(":", 1)[1] for l in out.splitlines() if l.startswith("package:"))
        return _text(("applis installées : " + ", ".join(paquets)) if paquets else f"aucune appli listée ({out[:120]})",
                     error=code != 0)
    if action == "capture":
        try:
            png = await capture(serie)
        except RuntimeError as exc:
            return _text(f"capture impossible : {exc}", error=True)
        image, mime = await asyncio.to_thread(_jpeg, png)
        b64 = base64.b64encode(image).decode()
        from jarvis_core.socle.util import ui_hook

        ui_hook.show("display", title="Écran de la tablette", subtitle=serie, mode="replace",
                     panels=[{"type": "image", "title": "Tablette", "src": f"data:{mime};base64,{b64}"}])
        return {"content": [{"type": "image", "data": b64, "mimeType": mime},
                            {"type": "text", "text": "capture de l'écran de l'appareil, montrée dans l'interface (rien n'est gardé)"}]}
    _, genre = await _shell(serie, _ETAT["genre"])
    if "tv" in genre.lower():
        return _text("c'est une télé Android : je n'y fais aucun geste par ADB, passe par tv_app, plex_play ou freebox.",
                     error=True)
    cmd, refus = await commande_geste(serie, a)
    if refus:
        return _text(refus, error=True)
    code, out = await _shell(serie, cmd)
    if code != 0 or any(m in out for m in ("Error", "Exception", "aborted")):
        return _text(f"l'appareil a refusé : {out[:200]}", error=True)
    fait = {"lancer": f"{a.get('paquet')} lancé", "toucher": "touché", "glisser": "glissé", "taper": "texte tapé",
            "touche": f"touche {a.get('touche')} envoyée"}[action]
    return _text(f"{fait}. Une capture permet de vérifier ce qui s'affiche.")


ANDROID_TOOLS = [android]

__all__ = ["ANDROID_TOOLS", "TOUCHES", "appareils", "commande_geste", "etat"]
