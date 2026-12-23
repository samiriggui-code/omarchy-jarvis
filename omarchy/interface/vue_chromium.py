"""Affichage de l'interface par Chromium au lieu de WebKitGTK (prototype du 11/12, réglage `interface.moteur`).

overlay.py garde toute sa logique (F12, orbe, pont du Core, chien de garde, fenêtres posées dans l'interface) ; ce module
lui fournit deux objets qui se comportent comme la WebView et la fenêtre GTK dont il se sert :

  - la page : un Chromium en mode application (profil ~/.local/share/jarvis/hud-chromium) piloté par son port de
    débogage (CDP, 127.0.0.1 seulement). Le JS part par Runtime.evaluate ; la page parle à overlay.py par la même API
    que sous WebKit (`window.webkit.messageHandlers.jarvis.postMessage`), rebranchée sur une liaison CDP ;
  - la fenêtre : Chromium n'est pas une couche Wayland « overlay ». Cachée, elle attend sur le bureau spécial
    `special:jarvis-hud` ; affichée, elle vient sur le bureau actif, en plein écran (par-dessus la barre, comme avant).

Aucune dépendance hors de la bibliothèque standard (le Python système n'a ni websockets ni websocket-client) : le client
WebSocket du CDP est écrit ici, en texte seulement.
"""
from __future__ import annotations

import base64
import json
import os
import shlex
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from gi.repository import GLib

PORT_CDP = int(os.environ.get("JARVIS_UI_CDP_PORT", "9446"))
PROFIL = Path(os.environ.get("JARVIS_UI_CHROMIUM_PROFIL", Path.home() / ".local/share/jarvis/hud-chromium"))
ESPACE = "special:jarvis-hud"
LIAISON = "__jarvisPost"

# Même API que sous WebKit pour la page ; un geste de souris compte comme « on la regarde » (TOUCH_HOLD_S d'overlay.py).
# Cadre principal seulement : les iframes (YouTube, Plex…) ne reçoivent ni la cale ni le ralenti d'animation.
_CALE = (
    "if(window.top===window&&!window.__jarvisCale){window.__jarvisCale=true;"
    "var __p=function(m){try{window." + LIAISON + "(String(m))}catch(e){}};"
    "window.webkit=window.webkit||{};window.webkit.messageHandlers={jarvis:{postMessage:__p}};"
    "var __t=0;addEventListener('pointermove',function(){var n=Date.now();if(n-__t>1000){__t=n;__p('touch')}},true);"
    "addEventListener('pointerdown',function(){__t=Date.now();__p('touch')},true);"
)

DRAPEAUX = (
    "--ozone-platform=wayland",
    "--no-first-run", "--no-default-browser-check", "--password-store=basic",
    "--autoplay-policy=no-user-gesture-required",          # vidéos avec le son sans geste, comme sous WebKit
    "--disable-background-timer-throttling",               # cachée, la page suit quand même le Core
    "--hide-crash-restore-bubble",
    # Aucune extension : celles installées pour tout le système (/usr/share/chromium/extensions, l'extension Claude)
    # ouvraient leur page de connexion dans une fenêtre sur le bureau de travail au premier lancement (11/12).
    "--disable-extensions", "--disable-component-extensions-with-background-pages",
    "--disable-features=Translate,MediaRouter,GlobalMediaControls",
    "--remote-debugging-address=127.0.0.1",
)


# Lot 2 (19/12) : par le socket de Hyprland (hypr_ipc, ~0,1 ms) au lieu d'un hyprctl par commande (~7 ms) ; afficher
# l'interface en enchaînait une dizaine dans le fil principal de la surcouche. Repli sur hyprctl si le socket ne répond pas.
def _hypr(*commandes: str) -> None:
    import hypr_ipc
    hypr_ipc.dispatch(*commandes)


def _hypr_json(quoi: str) -> object:
    import hypr_ipc
    return hypr_ipc.json_(quoi)


def _http_json(chemin: str, methode: str = "GET") -> object:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT_CDP}{chemin}", method=methode)
    with urllib.request.urlopen(req, timeout=3) as r:
        return json.loads(r.read().decode())


def cdp_repond() -> bool:
    try:
        _http_json("/json/version")
        return True
    except (OSError, ValueError):
        return False


# ── WebSocket minimal (RFC 6455, client, texte) ──────────────────────────────────────────────────────────────────────
def _masquer(d: bytes, m: bytes) -> bytes:
    if not d:
        return d
    k = (m * (len(d) // 4 + 1))[:len(d)]
    return (int.from_bytes(d, "big") ^ int.from_bytes(k, "big")).to_bytes(len(d), "big")


class _WS:
    def __init__(self, url: str) -> None:
        hote, _, chemin = url.removeprefix("ws://").partition("/")
        h, _, p = hote.partition(":")
        self.s = socket.create_connection((h, int(p or 80)), timeout=5)
        cle = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /{chemin} HTTP/1.1\r\nHost: {hote}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                        f"Sec-WebSocket-Key: {cle}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        rep = b""
        while b"\r\n\r\n" not in rep:
            c = self.s.recv(4096)
            if not c:
                raise OSError("poignée de main WebSocket interrompue")
            rep += c
        tete, self.tampon = rep.split(b"\r\n\r\n", 1)
        if b" 101 " not in tete.split(b"\r\n", 1)[0]:
            raise OSError("poignée de main WebSocket refusée : " + tete.split(b"\r\n", 1)[0].decode(errors="replace"))
        self.s.settimeout(None)
        self.verrou = threading.Lock()

    def envoyer(self, donnees: str | bytes, op: int = 1) -> None:
        d = donnees.encode() if isinstance(donnees, str) else donnees
        n, m = len(d), os.urandom(4)
        tete = bytes([0x80 | op])
        if n < 126:
            tete += bytes([0x80 | n])
        elif n < 65536:
            tete += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            tete += bytes([0x80 | 127]) + struct.pack(">Q", n)
        with self.verrou:
            self.s.sendall(tete + m + _masquer(d, m))

    def _lire(self, n: int) -> bytes:
        while len(self.tampon) < n:
            c = self.s.recv(65536)
            if not c:
                raise OSError("WebSocket fermé")
            self.tampon += c
        d, self.tampon = self.tampon[:n], self.tampon[n:]
        return d

    def recevoir(self) -> str:
        morceaux = b""
        while True:
            b0, b1 = self._lire(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._lire(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._lire(8))[0]
            if b1 & 0x80:
                m = self._lire(4)
                d = _masquer(self._lire(n), m)
            else:
                d = self._lire(n)
            if op == 8:
                raise OSError("WebSocket fermé par Chromium")
            if op == 9:
                self.envoyer(d, 10)
                continue
            if op == 10:
                continue
            morceaux += d
            if b0 & 0x80:
                return morceaux.decode("utf-8", "replace")

    def fermer(self) -> None:
        try:
            self.s.close()
        except OSError:
            pass


class _CDP:
    def __init__(self, url: str, sur_evenement) -> None:
        self.ws = _WS(url)
        self.n = 0
        self.attentes: dict[int, object] = {}
        self.verrou = threading.Lock()
        self.sur_evenement = sur_evenement
        threading.Thread(target=self._boucle, daemon=True).start()

    def appeler(self, methode: str, params: dict | None = None, rappel=None) -> None:
        with self.verrou:
            self.n += 1
            i = self.n
            if rappel is not None:
                self.attentes[i] = rappel
        self.ws.envoyer(json.dumps({"id": i, "method": methode, "params": params or {}}))

    def _boucle(self) -> None:
        try:
            while True:
                m = json.loads(self.ws.recevoir())
                if "id" in m:
                    r = self.attentes.pop(m["id"], None)
                    if r is not None:
                        r(m)
                else:
                    self.sur_evenement(m.get("method"), m.get("params") or {})
        except (OSError, ValueError):
            pass
        self.sur_evenement("__ferme__", {})


# ── Les deux objets que voit overlay.py ──────────────────────────────────────────────────────────────────────────────
class _Valeur:
    """Ce que rend evaluate_javascript_finish sous WebKit (JSCValue) : juste ce que le chien de garde lit."""

    def __init__(self, v: object) -> None:
        self.v = v

    def is_number(self) -> bool:
        return isinstance(self.v, (int, float)) and not isinstance(self.v, bool)

    def to_int32(self) -> int:
        return int(self.v) if self.is_number() else 0


class _Page:
    def __init__(self, vue: "VueChromium") -> None:
        self.vue = vue

    def evaluate_javascript(self, code: str, *a) -> None:
        rappel = a[4] if len(a) > 4 else None
        cdp = self.vue.cdp
        if cdp is None:
            return
        r = (lambda m: GLib.idle_add(lambda: (rappel(self, m), False)[1])) if rappel else None
        try:
            cdp.appeler("Runtime.evaluate", {"expression": code, "returnByValue": True}, r)
        except OSError:
            pass

    @staticmethod
    def evaluate_javascript_finish(res: object) -> _Valeur:
        return _Valeur((((res or {}).get("result") or {}).get("result") or {}).get("value"))   # type: ignore[union-attr]

    def load_uri(self, url: str) -> None:
        if self.vue.cdp is not None:
            try:
                self.vue.cdp.appeler("Page.navigate", {"url": url})
            except OSError:
                pass

    def terminate_web_process(self) -> None:
        self.vue.relancer("page figée")

    def connect(self, signal: str, rappel) -> None:
        self.vue.signaux[signal] = rappel

    def realize(self) -> None:
        pass


class _Fenetre:
    def __init__(self, vue: "VueChromium") -> None:
        self.vue = vue

    def show_all(self) -> None:
        self.vue.montrer()

    def hide(self) -> None:
        self.vue.cacher()

    @staticmethod
    def _ecran() -> dict:
        """L'écran de la fenêtre de l'interface (Lot 1, 19/12 : avant, l'écran actif), en px logiques."""
        import espace_ecrans
        return espace_ecrans.ecran_de(VueChromium._adresse()) or {}

    def get_allocated_width(self) -> int:
        return int(self._ecran().get("l", 1920))

    def get_allocated_height(self) -> int:
        return int(self._ecran().get("h", 1080))

    def input_shape_combine_region(self, _region: object) -> None:
        pass          # une vraie fenêtre : les applis posées dans l'interface passent DEVANT elle (overlay._placer)


class VueChromium:
    def __init__(self, url: str, script_page: str, sur_message) -> None:
        self.url = url
        self.script = _CALE + script_page + "}"
        self.sur_message = sur_message
        self.signaux: dict[str, object] = {}
        self.cdp: _CDP | None = None
        self.affichee = False
        self.precedente: str | None = None         # fenêtre qui avait le focus avant l'affichage
        self.page = _Page(self)
        self.fenetre = _Fenetre(self)
        self._verrou = threading.Lock()
        self._connexion = False
        threading.Thread(target=self._connecter, daemon=True).start()

    # ── Chromium et sa page ──────────────────────────────────────────────────────────────────────────────────────────
    def _lancer(self) -> None:
        PROFIL.mkdir(parents=True, exist_ok=True)
        argv = ["chromium", *DRAPEAUX, f"--remote-debugging-port={PORT_CDP}", f"--user-data-dir={PROFIL}",
                f"--app={self.url}"]
        # Lancé PAR Hyprland sur le bureau caché : la fenêtre n'apparaît jamais sur le bureau de travail au démarrage.
        cmd = shlex.join(argv).replace("\\", "\\\\").replace('"', '\\"')
        _hypr(f'hl.dsp.exec_cmd("{cmd}", {{ workspace = "{ESPACE} silent" }})')
        print("[chromium] lancé sur " + ESPACE, file=sys.stderr, flush=True)

    def _connecter(self) -> None:
        with self._verrou:
            if self._connexion:
                return
            self._connexion = True
        try:
            if not cdp_repond():
                self._lancer()
                fin = time.monotonic() + 30
                while not cdp_repond():
                    if time.monotonic() > fin:
                        print("[chromium] le port de débogage ne répond pas : nouvel essai dans 5 s", file=sys.stderr, flush=True)
                        time.sleep(5)
                        self._connexion = False
                        threading.Thread(target=self._connecter, daemon=True).start()
                        return
                    time.sleep(0.5)
            cible = None
            for _ in range(40):
                cibles = [c for c in (_http_json("/json/list") or []) if c.get("type") == "page"]   # type: ignore[union-attr]
                cible = next((c for c in cibles if str(c.get("url", "")).startswith(self.url)), None) or (cibles[0] if cibles else None)
                if cible:
                    break
                time.sleep(0.25)
            if not cible:
                raise OSError("aucune page dans Chromium")
            cdp = _CDP(cible["webSocketDebuggerUrl"], self._evenement)
            cdp.appeler("Runtime.enable")
            cdp.appeler("Page.enable")
            cdp.appeler("Runtime.addBinding", {"name": LIAISON})
            cdp.appeler("Page.addScriptToEvaluateOnNewDocument", {"source": self.script})
            cdp.appeler("Page.navigate", {"url": self.url})      # recharge : la cale est en place dès le premier script
            self.cdp = cdp
            self._permissions()
            print("[chromium] page reliée (CDP)", file=sys.stderr, flush=True)
            GLib.idle_add(self._ranger_au_demarrage)
        except (OSError, ValueError, KeyError) as exc:
            if not cdp_repond():
                # Chromium s'est fermé pendant qu'on s'y reliait (son port répondait encore à la perte de liaison) :
                # rien d'anormal, l'essai suivant le relance aussitôt.
                print("[chromium] fermé pendant la reconnexion : relance", file=sys.stderr, flush=True)
                self._connexion = False
                threading.Thread(target=self._connecter, daemon=True).start()
                return
            print(f"[chromium] connexion impossible ({exc}) : nouvel essai dans 5 s", file=sys.stderr, flush=True)
            time.sleep(5)
            self._connexion = False
            threading.Thread(target=self._connecter, daemon=True).start()
            return
        self._connexion = False

    def _ranger_au_demarrage(self) -> bool:
        """Surcouche (re)démarrée alors que Chromium tournait encore, HUD affiché : la fenêtre restait en plein écran sur
        le bureau de travail, page invisible (écran blanc, 19/12). Pas encore affichée : on la range sur le bureau caché."""
        if not self.affichee:
            self.fenetre.hide()
            print("[chromium] fenêtre rangée sur " + ESPACE + " au démarrage", file=sys.stderr, flush=True)
        return False

    def _permissions(self) -> None:
        """Seule la caméra (fenêtre caméra) est accordée à l'interface, jamais le micro — comme sous WebKit."""
        try:
            ws = _WS(_http_json("/json/version")["webSocketDebuggerUrl"])   # type: ignore[index]
            ws.envoyer(json.dumps({"id": 1, "method": "Browser.grantPermissions", "params": {
                "permissions": ["videoCapture"], "origin": self.url.rstrip("/")}}))
            ws.recevoir()
            ws.fermer()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"[chromium] permission caméra non posée ({exc})", file=sys.stderr, flush=True)

    def _evenement(self, methode: str, p: dict) -> None:
        if methode == "Runtime.bindingCalled" and p.get("name") == LIAISON:
            GLib.idle_add(lambda: (self.sur_message(str(p.get("payload", ""))), False)[1])
        elif methode == "Page.loadEventFired":
            if r := self.signaux.get("load-changed"):
                GLib.idle_add(lambda: (r(self.page, "fini"), False)[1])   # type: ignore[operator]
        elif methode == "Runtime.exceptionThrown":
            d = (p.get("exceptionDetails") or {})
            print("CONSOLE JS ERROR " + str((d.get("exception") or {}).get("description") or d.get("text"))[:300],
                  file=sys.stderr, flush=True)
        elif methode == "Inspector.targetCrashed":
            self.relancer("onglet planté")
        elif methode == "__ferme__":
            self.cdp = None
            print("[chromium] liaison perdue : reconnexion", file=sys.stderr, flush=True)
            if r := self.signaux.get("web-process-terminated"):
                GLib.idle_add(lambda: (r(self.page, "chromium"), False)[1])   # type: ignore[operator]
            threading.Thread(target=self._connecter, daemon=True).start()

    def relancer(self, pourquoi: str) -> None:
        """Page figée ou plantée : Chromium est fermé puis relancé (la liaison perdue déclenche la reconnexion)."""
        print(f"[chromium] relance : {pourquoi}", file=sys.stderr, flush=True)
        a = self._adresse()
        self.cdp = None
        subprocess.run(["pkill", "-f", f"user-data-dir={PROFIL}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if a is None:
            threading.Thread(target=self._connecter, daemon=True).start()

    def arreter(self) -> None:
        subprocess.run(["pkill", "-f", f"user-data-dir={PROFIL}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ── La fenêtre dans Hyprland ─────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _adresse() -> str | None:
        for c in _hypr_json("clients") or []:                                   # type: ignore[union-attr]
            try:
                cmd = Path(f"/proc/{int(c.get('pid') or 0)}/cmdline").read_bytes()
            except OSError:
                continue
            if str(PROFIL).encode() in cmd:
                return c["address"]
        return None

    def montrer(self) -> None:
        a = self._adresse()
        if not a:
            print("[chromium] fenêtre introuvable : affichage impossible pour l'instant", file=sys.stderr, flush=True)
            return
        actif = _hypr_json("activewindow") or {}
        if isinstance(actif, dict) and actif.get("address") not in (None, a):
            self.precedente = actif.get("address")
        ws = (_hypr_json("activeworkspace") or {}).get("id", 1)                 # type: ignore[union-attr]
        # Un seul plein écran par bureau : l'interface le prend à la fenêtre qui l'avait (un film dans mpv) ; on note
        # laquelle et comment (1 = agrandie, 2 = plein écran) pour le lui rendre à la fermeture (11/12).
        self.plein_ecran = next(((c["address"], int(c.get("fullscreen") or 0)) for c in (_hypr_json("clients") or [])   # type: ignore[union-attr]
                                 if (c.get("workspace") or {}).get("id") == ws and c.get("address") != a
                                 and int(c.get("fullscreen") or 0) > 0), None)
        _hypr(f'hl.dsp.window.move({{ workspace = "{ws}", follow = false, window = "address:{a}" }})',
              f'hl.dsp.focus({{ window = "address:{a}" }})',
              f'hl.dsp.window.fullscreen({{ mode = "fullscreen", action = "set", window = "address:{a}" }})')
        self.affichee = True

    def cacher(self) -> None:
        a = self._adresse()
        self.affichee = False
        if not a:
            return
        _hypr(f'hl.dsp.window.fullscreen({{ mode = "fullscreen", action = "unset", window = "address:{a}" }})',
              f'hl.dsp.window.move({{ workspace = "{ESPACE}", follow = false, window = "address:{a}" }})')
        if self.precedente:
            _hypr(f'hl.dsp.focus({{ window = "address:{self.precedente}" }})')
        if pe := getattr(self, "plein_ecran", None):             # le film retrouve son plein écran
            self.plein_ecran = None
            mode = "fullscreen" if pe[1] >= 2 else "maximized"
            _hypr(f'hl.dsp.window.fullscreen({{ mode = "{mode}", action = "set", window = "address:{pe[0]}" }})')

    def clavier(self, actif: bool) -> None:
        """Affichée, la fenêtre Chromium a déjà le clavier (une vraie fenêtre) : rien à faire de plus pour l'instant."""
        if actif and self.affichee and (a := self._adresse()):
            _hypr(f'hl.dsp.focus({{ window = "address:{a}" }})')

    def placer_devant(self, adresse: str) -> None:
        """Une appli posée dans un panneau de l'interface passe devant la fenêtre Chromium."""
        _hypr(f'hl.dsp.window.alter_zorder({{ mode = "top", window = "address:{adresse}" }})')


def fermer_si_ouvert() -> None:
    """Retour à WebKit : le Chromium de l'interface, s'il tourne encore, est fermé."""
    subprocess.run(["pkill", "-f", f"user-data-dir={PROFIL}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
