#!/usr/bin/env python3
"""Surcouche JARVIS : l'interface plein écran par-dessus le bureau Omarchy.

GTK3 + gtk-layer-shell (couche « overlay » Wayland) + WebKitGTK, avec le
Python système (paquets python-gobject, webkit2gtk-4.1, gtk-layer-shell).

  - affiche l'export statique de l'interface (out/), servi en local ;
  - plein écran opaque, cliquable (fiches des nœuds), jamais le clavier ;
  - apparaît au réveil (« Hey Jarvis ») ; un échange simple se retire en fondu
    quand Jarvis retourne au repos ; elle reste tant qu'elle montre du contenu
    (« hold » envoyé par la page) ; « mode bureau », F12 ou ✕ la ferment.

L'état vient du pont de l'orbe (socket Unix $XDG_RUNTIME_DIR/jarvis/orb.sock).
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import socket
import sys
import subprocess
import threading
import time
from pathlib import Path

import cairo
import gi

gi.require_foreign("cairo")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, GtkLayerShell, WebKit2  # noqa: E402

import espace_dispositions  # noqa: E402
import espace_ecrans  # noqa: E402
import hypr_ipc  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
# Sentinelle 3D de l'écran de démarrage : usage privé, hors dépôt (voir SentinelleGLB.tsx).
ASSETS_PRIVES = Path(os.environ.get("JARVIS_ASSETS_PRIVES", Path.home() / "Projects/jarvis-assets/sentinelle"))
PORT = int(os.environ.get("JARVIS_UI_PORT", "8768"))
SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "jarvis" / "orb.sock"
HIDE_AFTER_S = 4.0   # repos → disparition (laisse finir la dernière phrase)
TOUCH_HOLD_S = 8.0   # la souris bouge dessus : on la garde ouverte
FADE_MS = 450
CHIEN_PAS_S = 5      # chien de garde : un aller-retour JS toutes les 5 s
CHIEN_S = 15         # sans réponse depuis 15 s (interface affichée) : la page est figée, on la relance
CHIEN_IMAGES_S = 10  # page vivante mais AUCUNE image dessinée depuis 10 s (interface affichée) : affichage figé, on relance
# Plafond (19/12) : le 18/12, 2 113 rechargements « affichage figé » en 13 h (un toutes les ~17 s). Au-delà de
# CHIEN_PLAFOND rechargements pour un affichage figé en 10 min, on n'en refait plus : on l'écrit une fois et on attend.
CHIEN_PLAFOND = 6


PONT_PORT = int(os.environ.get("JARVIS_UI_WS_PORT", "8767"))


def pont_pret(port: int = PONT_PORT) -> bool:
    """Le pont du Core écoute-t-il sur 127.0.0.1:<port> ? Lu dans la table des sockets du noyau, SANS s'y connecter :
    une connexion d'essai laisserait une poignée de main ratée dans le journal du Core à chaque coup d'œil."""
    cible = f"0100007F:{port:04X}"
    try:
        with open("/proc/net/tcp", encoding="ascii") as f:
            next(f, None)
            return any(c[1] == cible and c[3] == "0A" for c in (l.split() for l in f) if len(c) > 3)   # 0A = LISTEN
    except OSError:
        return True                                    # sans /proc : on laisse l'interface essayer, comme avant


# Politique de contenu (4/11, repris de Cindy) : le code de l'interface ne vient QUE d'elle-même — aucun script d'un
# autre site, ni greffon, ni formulaire envoyé ailleurs, ni page qui l'encadre. Les images, vidéos, cadres et connexions
# restent ouverts : l'interface montre le monde (Plex, Home Assistant, caméras, actualités, Sketchfab, YouTube).
# 'unsafe-inline' : l'export statique de Next écrit ses données de page en scripts en ligne.
CSP = "; ".join((
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: http: https:",
    "media-src 'self' data: blob: http: https:",
    "font-src 'self' data:",
    "connect-src 'self' data: blob: http: https: ws: wss:",
    "frame-src 'self' http: https:",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
))


class _Handler(http.server.SimpleHTTPRequestHandler):
    """/prive/… est lu dans ASSETS_PRIVES (modèles à usage privé, hors dépôt, jamais copiés dans out/).
    /_pont dit si le pont du Core écoute : l'interface n'ouvre son WebSocket qu'à ce moment (lib/api/pont.ts), sinon
    chaque tentative pendant un redémarrage du Core s'écrit « Connection refused » dans la console."""

    def do_GET(self) -> None:
        if self.path.split("?", 1)[0] == "/_pont":
            corps = json.dumps({"pret": pont_pret()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)
            return
        super().do_GET()

    def translate_path(self, path: str) -> str:
        chemin = path.split("?", 1)[0].split("#", 1)[0]
        if chemin.startswith("/prive/"):
            cible = (ASSETS_PRIVES / chemin[len("/prive/"):]).resolve()
            return str(cible) if cible.is_relative_to(ASSETS_PRIVES.resolve()) else str(ASSETS_PRIVES / "_interdit_")
        return super().translate_path(path)

    def end_headers(self) -> None:
        # La page d'accueil et les données sont REVÉRIFIÉES à chaque chargement : sinon WebKit gardait une ancienne
        # index.html qui réclamait les fichiers d'une compilation précédente (404), et l'interface tournait avec du code
        # périmé (la salle de situation ne s'affichait pas, 14/10). Les fichiers /_next/static/ portent leur empreinte
        # dans leur nom : eux peuvent rester en cache.
        if self.path.startswith("/_next/static/"):
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


def serve_static() -> None:
    """Next exporte des chemins absolus (/_next/…) : il faut un vrai serveur."""
    handler = functools.partial(_Handler, directory=str(OUT))
    handler.log_message = lambda *a, **k: None  # type: ignore[assignment]
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


_NOMS_APPLIS = {"com.microsoft.vscode": "VS Code", "code": "VS Code", "chromium": "Chromium", "google-chrome": "Chrome",
                "firefox": "Firefox", "alacritty": "Terminal", "kitty": "Terminal", "foot": "Terminal", "ghostty": "Terminal",
                "com.mitchellh.ghostty": "Terminal", "org.gnome.nautilus": "Fichiers", "obsidian": "Obsidian", "spotify": "Spotify",
                "typora": "Typora", "org.pulseaudio.pavucontrol": "Son", "btop": "btop", "steam": "Steam", "discord": "Discord"}


def nom_appli(cls: str) -> str:
    c = (cls or "").strip()
    low = c.lower()
    if low in _NOMS_APPLIS:
        return _NOMS_APPLIS[low]
    if low.startswith("chrome-") and "web.whatsapp" in low:
        return "WhatsApp"
    if low.startswith("chrome-") or low.startswith("chromium-"):
        return "Appli web"
    return (c.rsplit(".", 1)[-1] or "Appli")[:14].capitalize()


def bureaux(n: int = 5) -> dict:
    """Bureaux 1..n d'Omarchy et les applis qui y tournent (NOMS d'applis seulement : jamais de titre de fenêtre,
    qui peut contenir un nom de fichier ou une adresse — mode tournage)."""
    # Lot 2 (19/12) : par le socket de Hyprland (0,1 ms) au lieu de deux hyprctl (~7 ms chacun), toutes les 3 s.
    clients, actif = hypr_ipc.json_("clients", None, 2), hypr_ipc.json_("activeworkspace", None, 2)
    if not isinstance(clients, list) or not isinstance(actif, dict):
        return {"actif": 0, "bureaux": []}
    out = []
    for i in range(1, n + 1):
        noms: list[str] = []
        for c in clients:
            if int((c.get("workspace") or {}).get("id") or 0) == i and c.get("mapped", True) and not c.get("hidden"):
                noms.append(nom_appli(str(c.get("class") or c.get("initialClass") or "")))
        out.append({"n": i, "applis": noms})
    return {"actif": int(actif.get("id") or 0), "bureaux": out}


def dnd_on() -> bool:
    try:
        out = subprocess.run(
            ["qs", "-p", "/usr/share/omarchy/shell", "ipc", "call", "notifications", "isDnd"],
            capture_output=True, text=True, timeout=3,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return False
    return out == "on"



# Tout ce qui fait du son dans l'interface se tait : vidéos et sons de la page, ET lecteurs intégrés
# (YouTube, Plex… dans des iframes : leur JS est hors de portée, on les vide).
_HUSH_JS = ("document.querySelectorAll('video,audio').forEach(v=>{try{v.pause()}catch(e){}});"
            "document.querySelectorAll('iframe').forEach(f=>{try{if(/youtube|youtu\\.be|plex|vimeo|dailymotion|soundcloud|spotify/i.test(f.src))f.src='about:blank';"
            "else f.contentDocument&&f.contentDocument.querySelectorAll('video,audio').forEach(v=>v.pause())}catch(e){}});"
            "window.dispatchEvent(new Event('jarvis-silence'))")

# ✋ / ✊ : pause et reprise SANS rien perdre. Les vidéos et sons de la page (et des iframes du même site) sont mis en pause
# et marqués ; les lecteurs YouTube intégrés reçoivent la commande de leur API (s'ils l'acceptent). La reprise ne relance
# que ce qui a été mis en pause ici.
_PAUSE_JS = ("(function(){const m=e=>{try{if(!e.paused){e.pause();e.dataset.jarvisPaused='1'}}catch(_){}};"
             "document.querySelectorAll('video,audio').forEach(m);"
             "document.querySelectorAll('iframe').forEach(f=>{try{if(/youtube/i.test(f.src)){f.contentWindow.postMessage("
             "JSON.stringify({event:'command',func:'pauseVideo',args:''}),'*');f.dataset.jarvisPaused='1'}"
             "else f.contentDocument&&f.contentDocument.querySelectorAll('video,audio').forEach(m)}catch(_){}});"
             "window.dispatchEvent(new Event('jarvis-pause'))})()")
_PLAY_JS = ("(function(){const r=e=>{try{if(e.dataset.jarvisPaused){delete e.dataset.jarvisPaused;e.play()}}catch(_){}};"
            "document.querySelectorAll('video,audio').forEach(r);"
            "document.querySelectorAll('iframe').forEach(f=>{try{if(f.dataset.jarvisPaused&&/youtube/i.test(f.src)){"
            "delete f.dataset.jarvisPaused;f.contentWindow.postMessage(JSON.stringify({event:'command',func:'playVideo',args:''}),'*')}"
            "else f.contentDocument&&f.contentDocument.querySelectorAll('video,audio').forEach(r)}catch(_){}});"
            "window.dispatchEvent(new Event('jarvis-play'))})()")

# Script posé dans la page avant les siens (WebKit et Chromium) : animation au ralenti quand l'interface est cachée
# (window.__jarvisPause, 1 image/s) et pouls de l'affichage (window.__jarvisImages, lu par le chien de garde).
SCRIPT_PAGE = (
    "(function(){var r=window.requestAnimationFrame.bind(window),c=window.cancelAnimationFrame.bind(window),n=0,"
    "en=new Map();window.__jarvisPause=false;"
    "var image=function(id,cb){en.set(id,{r:r(function(t){en.delete(id);cb(t)})})};"
    "window.requestAnimationFrame=function(cb){var id=++n;if(window.__jarvisPause)"
    "en.set(id,{s:setTimeout(function(){image(id,cb)},1000)});else image(id,cb);return id};"
    "window.cancelAnimationFrame=function(id){var e=en.get(id);if(!e)return;en.delete(id);"
    "if(e.s!==undefined)clearTimeout(e.s);if(e.r!==undefined)c(e.r)};"
    # Pouls de l'affichage (11/12) : compte les images réellement dessinées. Le JS peut rester vivant pendant que
    # WebKit ne pousse plus aucune image à l'écran ; le chien de garde le voit à ce compteur qui ne bouge plus.
    "window.__jarvisImages=0;(function p(){window.__jarvisImages++;window.requestAnimationFrame(p)})();})();"
)


def moteur_interface() -> str:
    """« webkit » (défaut) ou « chromium » : JARVIS_UI_MOTEUR, sinon [interface] moteur de jarvis.toml."""
    v = os.environ.get("JARVIS_UI_MOTEUR", "").strip()
    if not v:
        try:
            import tomllib
            with open(Path.home() / ".config/jarvis/jarvis.toml", "rb") as f:
                v = str((tomllib.load(f).get("interface") or {}).get("moteur") or "")
        except (OSError, ValueError):
            v = ""
    return "chromium" if v.strip().lower() == "chromium" else "webkit"


class Overlay:
    def __init__(self) -> None:
        self.holding = False
        self.moteur = moteur_interface()
        self.chromium = self.moteur == "chromium"
        if self.chromium:
            import vue_chromium
            self.vue = vue_chromium.VueChromium(f"http://127.0.0.1:{PORT}/", SCRIPT_PAGE,
                                                lambda m: self._on_page_msg(None, m))
            self.win, self.web = self.vue.fenetre, self.vue.page
            print("[interface] affichage par Chromium (prototype)", file=sys.stderr, flush=True)
        else:
            self._vue_webkit()
        self._commun()

    def _vue_webkit(self) -> None:
        self.win = Gtk.Window()
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_namespace(self.win, "jarvis-interface")
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM,
                     GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(self.win, edge, True)
        GtkLayerShell.set_exclusive_zone(self.win, -1)
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.NONE)

        screen = self.win.get_screen()
        if visual := screen.get_rgba_visual():
            self.win.set_visual(visual)
        self.win.set_app_paintable(True)

        settings = WebKit2.Settings()
        settings.set_enable_webgl(True)
        settings.set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.ALWAYS)
        settings.set_enable_developer_extras(False)
        settings.set_enable_write_console_messages_to_stdout(True)   # erreurs JavaScript dans le journal de jarvis-interface
        # Fenêtres média : lecture sans geste, HLS (MSE), caméra.
        settings.set_media_playback_requires_user_gesture(False)
        settings.set_enable_mediasource(True)
        settings.set_enable_media_stream(True)
        # Lecture AVEC le son sans geste : la politique par défaut de WebKitGTK est « sans le son » — YouTube démarrait
        # muet puis se mettait en PAUSE dès que le son était rétabli (fenêtre bloquée à 00:00, 12/10).
        self.web = WebKit2.WebView(settings=settings,
                                   website_policies=WebKit2.WebsitePolicies(autoplay=WebKit2.AutoplayPolicy.ALLOW))
        rgba = self.web.get_background_color()
        rgba.red = rgba.green = rgba.blue = rgba.alpha = 0.0
        self.web.set_background_color(rgba)
        # Clic sur l'orbe → la page poste « close » ici.
        ucm = self.web.get_user_content_manager()
        # Interface CACHÉE = presque aucun rendu : WebKit continuait d'animer l'orbe 3D et le fond à plein régime derrière
        # le bureau (~0,8 cœur, 94 °C le 12/10). Tant que window.__jarvisPause est vrai, chaque image d'animation est
        # repoussée d'une seconde (1 image/s) ; show() la remet à faux et tout repart à pleine cadence.
        # Identifiant propre, que cancelAnimationFrame sait annuler à chaque phase (attente d'une seconde, puis image
        # demandée) : avant, il recevait l'identifiant d'un setTimeout et n'annulait rien, et une scène WebGL démontée
        # pendant que l'interface était cachée (la Sentinelle en fin de démarrage) continuait de rendre après dispose() :
        # « glTexStorage2D: Texture is immutable », « Framebuffer is incomplete: Attachment has zero size ».
        ucm.add_script(WebKit2.UserScript.new(
            SCRIPT_PAGE, WebKit2.UserContentInjectedFrames.TOP_FRAME, WebKit2.UserScriptInjectionTime.START, None, None))
        ucm.register_script_message_handler("jarvis")
        ucm.connect("script-message-received::jarvis", self._on_page_msg)
        self.web.connect("permission-request", self._permission)
        self.holding = False
        self.web.connect("motion-notify-event", self._touched)
        self.web.connect("button-press-event", self._touched)
        self.web.load_uri(f"http://127.0.0.1:{PORT}/")
        self.win.add(self.web)

    def _commun(self) -> None:
        self.visible = False
        self.closed_at = 0.0     # fermée par l'utilisateur
        self.sticky = False      # True : reste affichée jusqu'au « mode bureau »
        self.state = "idle"
        self.quiet_since: float | None = None
        self.sock: socket.socket | None = None  # pont de l'orbe (écrit par listen)
        self.last_touch = 0.0
        self.web.realize()  # charge la page en avance : apparition instantanée
        GLib.timeout_add(500, self._tick)

        # Chien de garde (21/11) : un WebKitWebProcess planté (SIGSEGV du compositeur le 17/11) ou figé laissait la fenêtre
        # vide pour toujours — overlay.py vivait, systemd ne relançait rien, la voix marchait mais plus d'affichage.
        # Planté : on recharge. Figé : la page ne répond plus à un aller-retour JS pendant CHIEN_S → on tue et on recharge.
        self.chien_envoi: float | None = None   # heure de l'aller-retour en attente
        self.relances: list[float] = []
        self.images_vu: int | None = None       # dernier compteur d'images lu, et depuis quand il n'a pas bougé
        self.images_t = 0.0
        self.affichee_t = 0.0                   # heure du dernier show() : on laisse la page repartir avant de juger
        self.web.connect("web-process-terminated", self._web_mort)
        self.web.connect("load-changed", self._charge)
        GLib.timeout_add_seconds(CHIEN_PAS_S, self._chien)

    def _relancer(self, pourquoi: str) -> None:
        now = time.monotonic()
        self.relances = [t for t in self.relances if now - t < 600] + [now]
        print(f"[chien] {pourquoi} : page rechargée (visible={self.visible}, {len(self.relances)} relance(s) en 10 min)",
              file=sys.stderr, flush=True)
        self.chien_envoi = None
        self.web.load_uri(f"http://127.0.0.1:{PORT}/")

    def _web_mort(self, _web, raison) -> None:
        self._relancer(f"WebKitWebProcess terminé ({getattr(raison, 'value_nick', raison)})")

    def _charge(self, _web, ev) -> None:
        # Après un rechargement, la page repart « visible » : si l'interface est cachée, on remet la pause et l'opacité 0.
        if ev in (WebKit2.LoadEvent.FINISHED, "fini") and not self.visible:
            self._js("document.body.style.opacity=0;window.__jarvisPause=true")

    def _chien(self) -> bool:
        now = time.monotonic()
        if self.chien_envoi is not None:
            if now - self.chien_envoi >= CHIEN_S:
                if self.visible:
                    self.web.terminate_web_process()   # déclenche web-process-terminated → _relancer
                    print(f"[chien] page figée depuis {now - self.chien_envoi:.0f} s : processus tué", file=sys.stderr, flush=True)
                    self.chien_envoi = None
            return True
        envoi = now
        self.chien_envoi = envoi

        def retour(web, res) -> None:
            images = None
            try:
                val = web.evaluate_javascript_finish(res)
                images = val.to_int32() if val is not None and val.is_number() else None
            except GLib.Error:
                pass                                   # page en cours de chargement : elle a répondu quand même
            if self.chien_envoi == envoi:
                self.chien_envoi = None
            self._pouls(images)

        # -1 : le moteur dit la page cachée (fenêtre recouverte, autre bureau) — il ne dessine plus, ce n'est pas figé.
        self.web.evaluate_javascript("document.visibilityState==='hidden'?-1:(window.__jarvisImages|0)",
                                     -1, None, None, None, retour)
        return True

    def _pouls(self, images: int | None) -> None:
        """Page vivante : ses images avancent-elles ? Affichée depuis assez longtemps et compteur immobile → relance."""
        now = time.monotonic()
        if images is None or images < 0 or not self.visible or images != self.images_vu:
            self.images_vu, self.images_t = images, now
            return
        if now - max(self.images_t, self.affichee_t) >= CHIEN_IMAGES_S:
            self.images_vu, self.images_t = None, now
            self.figes = [t for t in getattr(self, "figes", []) if now - t < 600]
            if len(self.figes) >= CHIEN_PLAFOND:
                if not getattr(self, "plafond_dit", False):
                    self.plafond_dit = True
                    print(f"[chien] affichage figé (compteur {images}) : plafond de {CHIEN_PLAFOND} rechargements en "
                          "10 min atteint, plus de rechargement pour ce motif", file=sys.stderr, flush=True)
                return
            self.plafond_dit = False
            self.figes.append(now)
            self._relancer(f"affichage figé (aucune image depuis {CHIEN_IMAGES_S} s, page vivante, compteur {images})")

    def _on_page_msg(self, _ucm, res) -> None:
        # WebKit2 4.1 : JavascriptResult ; versions récentes : JSCValue direct.
        val = res.get_js_value() if hasattr(res, "get_js_value") else res
        msg = val.to_string() if hasattr(val, "to_string") else str(val)
        if msg == "close":
            self.close()
        elif msg == "touch":      # Chromium : la souris bouge sur l'interface (sous WebKit, motion-notify-event)
            self.last_touch = time.monotonic()
        elif msg in ("media:on", "media:off"):   # vidéo en lecture : Jarvis n'écoute que « Hey Jarvis »
            self._tell("media " + msg[6:])
        elif msg.startswith("say:"):       # clic dans la page (quiz, bouton) = réponse à Jarvis
            self.last_touch = time.monotonic()
            self._tell("say " + msg[4:].replace("\n", " ")[:500])
        elif msg == "orb":        # clic sur l'orbe central : stop / reprise (le Core décide)
            self.last_touch = time.monotonic()
            self._tell("orb")
        elif msg == "kbd:on":     # fenêtre de mot de passe : le clavier va à l'interface, le temps de la saisie
            self._kbd(True)
        elif msg == "kbd:chat":   # fenêtre « Écrire à Jarvis » ouverte : le clavier reste à l'interface (15 min par frappe)
            self.last_touch = time.monotonic()
            self._kbd(True, ttl=900)
        elif msg.startswith("ws:") and msg[3:].isdigit() and 1 <= int(msg[3:]) <= 10:
            # Icône d'un bureau : l'interface s'efface et on arrive directement sur ce bureau (sans passer par Jarvis).
            n = int(msg[3:])
            self.close()
            hypr_ipc.dispatch(f'hl.dsp.focus({{ workspace = "{n}" }})')
        elif msg.startswith("espace:"):   # espaces de travail (Lot 3) : lister, enregistrer, rappeler, supprimer
            self.last_touch = time.monotonic()
            self._espace_message(msg[7:])
        elif msg.startswith("etat:"):     # état de l'interface (fenêtres affichées), tenu par la page : relayé au Core
            self._tell("uistate " + msg[5:].replace("\n", " ")[:20000])
        elif msg.startswith("tvretry:"):   # fenêtre de vérification télé : « Réessayer » (le Core relance et revérifie)
            self.last_touch = time.monotonic()
            self._tell("tvretry " + "".join(ch for ch in msg[8:] if ch.isalnum())[:20])
        elif msg.startswith("ask:"):   # demande écrite : vaut une phrase dite, Jarvis répond à voix haute
            self.last_touch = time.monotonic()
            self._tell("say " + " ".join(msg[4:].split())[:4000])
        elif msg.startswith("graphe:"):   # la vue graphe : demander l'état, une carte déplacée ou ouverte
            self.last_touch = time.monotonic()
            self._tell("graphe " + " ".join(msg[7:].split())[:300])
        elif msg.startswith("veille:"):   # la vue Veille : demander l'état, ou marquer une menace traitée
            self.last_touch = time.monotonic()
            self._tell("veille " + " ".join(msg[7:].split())[:300])
        elif msg == "kbd:off":
            self._kbd(False)
        elif msg.startswith("pw:"):   # « pw:<id> <base64> » : transmis tel quel au Core (jamais journalisé ici)
            self._kbd(False)
            self._tell("pw " + msg[3:].replace("\n", "")[:600])
        elif msg.startswith("trou:"):
            self._trou_message(msg[5:])
        elif msg == "hold":       # vidéo / carte / caméra ouverte : on reste affiché
            self.holding = True
        elif msg == "release":
            self.holding = False

    @staticmethod
    def _permission(_web, req) -> bool:
        # Seule la caméra (getUserMedia vidéo) est accordée, pour la fenêtre caméra ; jamais le micro.
        if (isinstance(req, WebKit2.UserMediaPermissionRequest)
                and getattr(req.props, "is_for_video_device", True) and not getattr(req.props, "is_for_audio_device", False)):
            req.allow()
        else:
            req.deny()
        return True

    def _touched(self, *_a) -> bool:
        self.last_touch = time.monotonic()
        return False  # l'événement continue vers la page

    def _js(self, code: str) -> None:
        self.web.evaluate_javascript(code, -1, None, None, None, None, None)

    def show(self) -> None:
        # Seuls « Hey Jarvis », un geste ou une demande d'ouverture appellent show() : ça passe même en
        # « ne pas déranger » (le mode tournage coupe les notifications, pas Jarvis).
        if self.visible:
            return
        self.visible = True
        self.affichee_t = time.monotonic()
        self._bureaux_t = 0.0                # les icônes des bureaux se mettent à jour dès l'ouverture
        self._js("window.__jarvisPause=false")   # rendu à pleine cadence
        self._js("document.body.style.transition='opacity .45s';document.body.style.opacity=0;"
                 "requestAnimationFrame(()=>document.body.style.opacity=1)")
        self.win.show_all()
        self._trous_placer()
        self._ecrans_publier(force=True)
        self._tell("ui on")  # l'orbe flottante s'efface

    def _kbd(self, on: bool, ttl: int = 180) -> None:
        if self.chromium:
            self.vue.clavier(on)
        else:
            mode = GtkLayerShell.KeyboardMode.EXCLUSIVE if on else GtkLayerShell.KeyboardMode.NONE
            GtkLayerShell.set_keyboard_mode(self.win, mode)
        self._kbd_gen = getattr(self, "_kbd_gen", 0) + 1
        if on:   # filet : le clavier revient au bureau au bout de `ttl` s (seul le DERNIER délai compte)
            gen = self._kbd_gen
            GLib.timeout_add_seconds(ttl, lambda: (self._kbd(False) if gen == self._kbd_gen else None, False)[1])

    def hide(self) -> None:
        self._kbd(False)
        if not self.visible:
            return
        self.visible = False
        # Cachée = silencieuse : aucune vidéo ne continue de jouer derrière le bureau ; et presque aucun rendu.
        self._js("document.body.style.opacity=0;window.__jarvisPause=true;"
                 "" + _HUSH_JS + "")
        self._tell("ui off")
        self._trous_cacher()    # Netflix & co fermé (cachée = silencieuse) ; les applis attendent hors de l'écran
        GLib.timeout_add(FADE_MS, lambda: (self.win.hide() if not self.visible else None, False)[1])

    # ── Fenêtre de streaming (Chromium avec Widevine, profil ~/.local/share/jarvis/streaming) ──────────────────────
    # WebKitGTK n'a pas Widevine : Netflix, Prime, Disney+ et HBO Max tournent dans un Chromium posé SOUS l'interface.
    # La page laisse un trou transparent à la place de son panneau (« trou:x,y,l,h ») ; on y pose la fenêtre et les clics
    # y passent (région d'entrée de la surcouche percée au même endroit).
    @staticmethod
    def _stream_fenetre() -> str | None:
        for c in hypr_ipc.json_("clients", []) or []:
            try:
                cmd = Path(f"/proc/{int(c.get('pid') or 0)}/cmdline").read_bytes()
            except OSError:
                continue
            if b"/jarvis/streaming" in cmd:
                return c["address"]
        return None

    # ── Fenêtres posées dans l'interface (« trou:clé:x,y,l,h,largeur_page », « trou:clé:off ») ─────────────────────
    # clé = « streaming » (Chromium Widevine de Netflix & co) ou l'adresse Hyprland d'une appli (0x…). Les places
    # arrivent en pixels CSS : la page peut être zoomée, on convertit avec la largeur réelle de la fenêtre.
    _ADRESSE = re.compile(r"0x[0-9a-f]{4,16}")

    def _trou_message(self, corps: str) -> None:
        if not hasattr(self, "trous"):
            self.trous = {}
        cle, _, valeur = corps.partition(":")
        if not valeur:                      # ancien format « trou:x,y,l,h » ou « trou:off » : le streaming
            cle, valeur = "streaming", corps
        if cle != "streaming" and not self._ADRESSE.fullmatch(cle):
            return
        if valeur == "off":
            self.trous.pop(cle, None)
            print(f"trou {cle} retiré", file=sys.stderr, flush=True)
            self._region()
            self._stream_fermer() if cle == "streaming" else self._appli_rendre(cle)
            return
        try:
            r = [float(v) for v in valeur.split(",") if v.strip()]
        except ValueError:
            return
        if len(r) not in (4, 5):
            return
        echelle = self.win.get_allocated_width() / r[4] if len(r) == 5 and r[4] > 0 else 1.0
        self._echelle = echelle
        self.trous[cle] = tuple(round(v * echelle) for v in r[:4])
        print(f"trou {cle} : {self.trous[cle]} (échelle {echelle:.3f})", file=sys.stderr, flush=True)
        self._region()
        self._placer(cle)

    def _region(self) -> None:
        """Zone qui reçoit les clics : toute l'interface sauf les fenêtres posées dedans (les clics y passent)."""
        trous = list(getattr(self, "trous", {}).values()) if self.visible else []
        if not trous:
            self.win.input_shape_combine_region(None)
            return
        w, h = self.win.get_allocated_width(), self.win.get_allocated_height()
        reg = cairo.Region(cairo.RectangleInt(0, 0, max(w, 1), max(h, 1)))
        for t in trous:
            reg.subtract(cairo.RectangleInt(*t))
        self.win.input_shape_combine_region(reg)

    def _fenetre(self, cle: str) -> str | None:
        return self._stream_fenetre() if cle == "streaming" else cle

    def _placer(self, cle: str) -> None:
        a = self._fenetre(cle)
        trou = getattr(self, "trous", {}).get(cle) if self.visible else None
        if not a:
            return
        if trou:
            # Lot 1 (19/12) : l'écran OÙ EST l'interface (sous Chromium, celui de sa fenêtre), pas l'écran actif — avec
            # deux écrans, l'appli partait sur l'autre si la souris y était.
            ecran = espace_ecrans.ecran_de(self._adresse_hud())
            ox, oy = (ecran["x"], ecran["y"]) if ecran else (0, 0)
            x, y, l, h = trou
            cmds = [f'hl.dsp.window.float({{ window = "address:{a}", action = "enable" }})',
                    *([] if self._epinglee(a) else [f'hl.dsp.window.pin({{ window = "address:{a}" }})']),   # sur tous les bureaux
                    f'hl.dsp.window.resize({{ window = "address:{a}", x = {l}, y = {h}, exact = true }})',
                    f'hl.dsp.window.move({{ window = "address:{a}", x = {ox + x}, y = {oy + y}, exact = true }})']
        else:   # pas de place visible : hors de l'écran (elle continue, invisible, le temps d'y revenir)
            cmds = [f'hl.dsp.window.move({{ window = "address:{a}", x = -6000, y = 0, exact = true }})']
        print(f"fenêtre {cle} posée : {trou}", file=sys.stderr, flush=True)
        hypr_ipc.dispatch(*cmds)
        if trou and self.chromium:
            self.vue.placer_devant(a)          # sous Chromium, l'appli passe DEVANT l'interface (pas de trou percé)
        if trou and cle != "streaming":
            GLib.timeout_add(450, lambda: (self._verifier_taille(cle, a), False)[1])

    # ── Écrans (Lot 1, 19/12) ────────────────────────────────────────────────────────────────────────────────────────
    def _adresse_hud(self) -> str | None:
        """La fenêtre Hyprland de l'interface (Chromium) ; None sous WebKit (couche Wayland, sur l'écran actif)."""
        return self.vue._adresse() if self.chromium else None

    def _ecrans_publier(self, force: bool = False) -> bool:
        """La page reçoit les écrans (`jarvis-ecrans`) à l'affichage et à chaque changement d'écran ; rien si identique."""
        liste = espace_ecrans.ecrans()
        hud = espace_ecrans.ecran_de(self._adresse_hud(), liste)
        detail = json.dumps({"ecrans": liste, "hud": hud["nom"] if hud else None}, ensure_ascii=False)
        if force or detail != getattr(self, "_ecrans_dit", None):
            self._ecrans_dit = detail
            self._js("window.dispatchEvent(new CustomEvent('jarvis-ecrans',{detail:" + detail + "}))")
            print(f"[ecrans] {len(liste)} écran(s), interface sur {hud['nom'] if hud else '?'}", file=sys.stderr, flush=True)
        return False

    # ── Espaces de travail (Lot 3, 19/12) ────────────────────────────────────────────────────────────────────────────
    # « espace:liste », « espace:enregistrer:<nom> », « espace:rappeler:<id> », « espace:supprimer:<id> » ; la page reçoit
    # `jarvis-espaces` {espaces:[{id,nom,applis:[{nom,bureau,ouverte}]}], message}. Rien ne se lance : une appli fermée reste fermée.
    espaces = espace_dispositions.Magasin()

    def _espace_ignorer(self) -> set[str]:
        """L'interface elle-même et les applis posées dans ses panneaux ne font pas partie du bureau."""
        return {a for a in (self._adresse_hud(), *getattr(self, "trous", {})) if a}

    def _espace_message(self, corps: str) -> None:
        op, _, valeur = corps.partition(":")
        message = ""
        if op == "enregistrer":
            pe = getattr(self.vue, "plein_ecran", None) if self.chromium else None
            try:
                self.espaces.enregistrer(valeur, espace_dispositions.relever(
                    hypr_ipc.json_("clients", []) or [], espace_ecrans.ecrans(), self._espace_ignorer(), {pe[0]: pe[1]} if pe else None))
                message = "Espace enregistré"
            except ValueError as exc:
                message = str(exc)
            except OSError as exc:
                print(f"[espaces] écriture impossible : {exc!r}", file=sys.stderr, flush=True)
                message = "Enregistrement impossible"
        elif op == "rappeler":
            if d := self.espaces.lire(valeur):
                # L'interface s'efface d'abord (elle tient le plein écran du bureau), puis les applis se replacent.
                self.close()
                GLib.timeout_add(FADE_MS + 150, self._espace_rappeler, d["fenetres"])
                return
            message = "Espace introuvable"
        elif op == "supprimer":
            message = "Espace supprimé" if self.espaces.supprimer(valeur) else "Espace introuvable"
        elif op != "liste":
            return
        self._espaces_publier(message)

    def _espace_commandes(self, fenetres: list[dict], clients: list[dict], ecrans: list[dict]) -> tuple[list[str], int, list[str]]:
        bureaux_ = {int(b.get("id") or 0): b.get("monitorID") for b in hypr_ipc.json_("workspaces", []) or []}
        return espace_dispositions.commandes(fenetres, clients, ecrans, bureaux_, self._espace_ignorer())

    def _espace_rappeler(self, fenetres: list[dict]) -> bool:
        if self.visible:                      # rouverte entre-temps : on ne bouge rien sous elle
            return False
        cmds, n, absentes = self._espace_commandes(fenetres, hypr_ipc.json_("clients", []) or [], espace_ecrans.ecrans())
        hypr_ipc.dispatch(*cmds)
        print(f"[espaces] rappel : {n} appli(s) en place, {len(absentes)} fermée(s), {len(cmds)} commande(s)", file=sys.stderr, flush=True)
        return False

    def _espaces_publier(self, message: str = "") -> None:
        clients = hypr_ipc.json_("clients", []) or []
        detail = {"message": message, "espaces": [
            {"id": d["id"], "nom": d["nom"], "applis": [
                {"nom": nom_appli(f["classe"]), "bureau": f["bureau"], "ouverte": ouverte}
                for f, ouverte in espace_dispositions.ouvertes(d["fenetres"], clients, self._espace_ignorer())]}
            for d in self.espaces.liste()]}
        self._js("window.dispatchEvent(new CustomEvent('jarvis-espaces',{detail:" + json.dumps(detail, ensure_ascii=False) + "}))")

    def _hypr_evenement(self, nom: str, donnees: str) -> None:
        """Fil d'écoute Hyprland → fil GTK."""
        if nom in espace_ecrans.EVENEMENTS:
            GLib.idle_add(self._ecrans_publier)
        elif nom == "closewindow":            # Lot 2 : « closewindow>>55d1f0a2b3c0 » (adresse sans 0x)
            GLib.idle_add(self._appli_fermee, "0x" + donnees.strip().lower().removeprefix("0x"))

    def _appli_fermee(self, a: str) -> bool:
        """Une appli posée dans un panneau s'est fermée d'elle-même (Lot 2, 19/12) : on retire sa place et la page ferme
        le panneau (avant, le cadre restait vide). Le streaming garde son chemin (_stream_fermer)."""
        if a in getattr(self, "trous", {}):
            self.trous.pop(a, None)
            self._region()
            print(f"fenêtre {a} fermée par l'appli : panneau retiré", file=sys.stderr, flush=True)
            self._js("window.dispatchEvent(new CustomEvent('jarvis-fenetre-native',{detail:"
                     + json.dumps({"adresse": a, "evt": "fermee"}) + "}))")
        return False

    def _verifier_taille(self, cle: str, a: str) -> None:
        """Une appli qui refuse d'être plus petite (taille minimale) déborderait du panneau : la page reçoit ses
        proportions réelles et agrandit le cadre ; la nouvelle place revient ici et la fenêtre est reposée."""
        trou = getattr(self, "trous", {}).get(cle)
        if not trou:
            return
        w = next((c for c in hypr_ipc.json_("clients", []) or [] if c.get("address") == a), None)
        if w is None:
            return
        lw, lh = w.get("size", [0, 0])
        if lw > trou[2] + 4 or lh > trou[3] + 4:
            print(f"fenêtre {cle} plus grande que son panneau ({lw}x{lh}) : le panneau s'adapte", file=sys.stderr, flush=True)
            self._js(f"window.__jarvisTrouFormat && window.__jarvisTrouFormat({json.dumps(cle)}, {int(lw)}, {int(lh)})")

    def _trous_placer(self) -> None:
        self._region()
        for cle in list(getattr(self, "trous", {})):
            self._placer(cle)

    def _trous_cacher(self) -> None:
        """Interface cachée : Netflix & co se ferment (pas de son sans image), les applis attendent hors de l'écran."""
        self.win.input_shape_combine_region(None)
        for cle in list(getattr(self, "trous", {})):
            if cle == "streaming":
                self.trous.pop(cle, None)
                self._stream_fermer()
            else:
                self._placer(cle)

    def _appli_rendre(self, a: str) -> None:
        """Panneau fermé : l'appli n'est pas tuée, elle retourne sur le bureau (décrochée, rangée dans la mosaïque)."""
        hypr_ipc.dispatch(*[c for c in (f'hl.dsp.window.pin({{ window = "address:{a}" }})' if self._epinglee(a) else "",
                                         f'hl.dsp.window.float({{ window = "address:{a}", action = "disable" }})') if c])

    @staticmethod
    def _epinglee(a: str) -> bool:
        return any(c.get("address") == a and c.get("pinned") for c in hypr_ipc.json_("clients", []) or [])

    def _stream_fermer(self) -> None:
        if hasattr(self, "trous"):
            self.trous.pop("streaming", None)
        self._region()
        if a := self._stream_fenetre():
            hypr_ipc.dispatch(f'hl.dsp.window.close({{ window = "address:{a}" }})')

    def close(self) -> None:
        """Sortie demandée (mot, raccourci, bouton) : vidéos coupées, retour au bureau."""
        self.holding = False
        self.closed_at = time.monotonic()
        self._tell("media off")
        self._js("" + _HUSH_JS + ";"
                 "window.dispatchEvent(new Event('jarvis-close'))")
        self.hide()

    def open(self) -> None:
        self.closed_at = 0.0
        self.sticky = True        # demandée ou contenu à montrer : reste jusqu'au « mode bureau »
        self.show()

    def command(self, cmd: str) -> bool:
        if cmd == "close" or (cmd == "toggle" and self.visible):
            self.close()
        elif cmd in ("open", "toggle"):
            self.open()
        elif cmd == "parametres":        # « ouvre les paramètres » : l'interface s'affiche et la page Paramètres s'ouvre DEDANS
            self.open()
            self._js("window.dispatchEvent(new CustomEvent('jarvis-parametres'))")
        elif cmd == "silence":           # « arrête la musique » : les vidéos de l'interface se taisent
            self._tell("media off")
            self._js("" + _HUSH_JS + "")
        elif cmd == "media_pause":       # geste ✋ : pause, la position est gardée
            self._js(_PAUSE_JS)
        elif cmd == "media_play":        # geste ✊ : reprise de ce que ✋ a mis en pause
            self._js(_PLAY_JS)
        return False

    def _tell(self, cmd: str) -> None:
        try:
            if self.sock is not None:
                self.sock.sendall((cmd + "\n").encode())
        except OSError:
            pass

    def on_state(self, state: str) -> bool:
        """L'état de Jarvis ne fait plus apparaître l'interface (seuls « Hey Jarvis »,
        une demande explicite ou un contenu à montrer l'ouvrent). Il sert au retrait :
        ouverte par un simple « Hey Jarvis », elle repart quand Jarvis a fini de parler."""
        self.state = state
        self.quiet_since = time.monotonic() if state in ("idle", "followup") else None
        return False

    def woke(self) -> bool:
        # « Hey Jarvis » : Jarvis apparaît. Échange simple → il se retire tout seul
        # à la fin ; contenu affiché (vidéo, quiz, Ève…) → il reste ; « mode bureau » → il part.
        if not self.visible:
            self.sticky = False
            self.closed_at = 0.0
            self.show()
        return False

    def _tick(self) -> bool:
        now = time.monotonic()
        # Cachée (démarrage, page rechargée…) : le rendu reste au ralenti — réaffirmé toutes les 5 s, c'est gratuit.
        if not self.visible and now - getattr(self, "_pause_t", 0.0) > 5.0:
            self._pause_t = now
            self._js("window.__jarvisPause=true")
            # Moteur changé dans les Paramètres (interface.moteur) : on sort, systemd relance avec le nouveau.
            if moteur_interface() != self.moteur:
                print(f"[interface] moteur changé ({self.moteur} → {moteur_interface()}) : redémarrage",
                      file=sys.stderr, flush=True)
                if self.chromium:
                    self.vue.arreter()
                os._exit(3)
        # Interface affichée : les icônes des bureaux (1 à 5) suivent ce qui tourne dans chacun, toutes les 3 s.
        if self.visible and now - getattr(self, "_bureaux_t", 0.0) > 3.0:
            self._bureaux_t = now
            self._js("window.dispatchEvent(new CustomEvent('jarvis-bureaux',{detail:" + json.dumps(bureaux(), ensure_ascii=False) + "}))")
        if (self.visible and not self.sticky and not self.holding and self.quiet_since
                and now - self.quiet_since > HIDE_AFTER_S and now - self.last_touch > TOUCH_HOLD_S):
            self.hide()
        return True


def listen(ov: Overlay) -> None:
    """Suit l'état de Jarvis via le pont de l'orbe ; se reconnecte seul."""
    while True:
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(str(SOCK))
                ov.sock = s
                buf = b""
                while chunk := s.recv(4096):
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        try:
                            m = json.loads(line)
                        except ValueError:
                            continue
                        if m.get("t") == "state":
                            GLib.idle_add(ov.on_state, str(m.get("state")))
                        elif m.get("t") == "woke":
                            GLib.idle_add(ov.woke)
                        elif m.get("t") == "ui_cmd":
                            GLib.idle_add(ov.command, str(m.get("cmd")))
        except OSError:
            pass
        ov.sock = None          # plus de pont : _tell n'écrit pas dans une socket fermée
        time.sleep(2)


def main() -> None:
    if not (OUT / "index.html").is_file():
        raise SystemExit(f"interface non construite : {OUT} (npm run build)")
    serve_static()
    if moteur_interface() == "webkit":
        import vue_chromium
        vue_chromium.fermer_si_ouvert()       # retour à WebKit : le Chromium du prototype ne reste pas ouvert
    ov = Overlay()
    threading.Thread(target=listen, args=(ov,), daemon=True).start()
    hypr_ipc.Ecoute(ov._hypr_evenement).start()     # écrans branchés, retirés (Lot 1)
    if os.environ.get("JARVIS_UI_SHOW") == "1":  # test : affichage immédiat
        GLib.idle_add(ov.show)
    Gtk.main()


if __name__ == "__main__":
    main()
