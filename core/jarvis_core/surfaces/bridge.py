"""Pont Core ⇄ shell Omarchy — socket Unix, une ligne JSON par message.

Sortant (Core → orbe) :
  {"t": "state", "state": "idle|listening|thinking|speaking"}
  {"t": "level", "v": 0.0-1.0}            ~30 Hz pendant écoute / parole
  {"t": "bouche", "f": [4 × 0.0-1.0]}     ouvert, rond, large, dents, pendant qu'il parle (visage)
  {"t": "text", "role": "user|jarvis", "text": "..."}
  {"t": "mic", "ok": bool}                micro présent ou non

Entrant (orbe → Core), une ligne texte :
  listen            push-to-talk
  stop              coupe la parole / annule l'écoute
  say <texte>       message écrit, même chemin qu'une phrase dite
  mute | unmute     mot de réveil off / on

Les mêmes messages sortants sont diffusés en WebSocket sur 127.0.0.1:8767
(JARVIS_UI_WS_PORT) pour l'interface plein écran (omarchy/interface), plus
  {"t": "tool", "name": "...", "detail": "..."}   un outil vient d'être utilisé
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger("jarvis.desktop.bridge")


def socket_path() -> Path:
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    return base / "jarvis" / "orb.sock"


_COMMUNS = frozenset({"sys", "env", "systeme"})   # vus par tous les écrans : métriques, environnement, démarrage


# Envois en attente au plus par écran. Au-delà, l'écran ne lit plus (page figée, 20/12 21:07 : six rechargements en deux
# minutes) : il est déconnecté (le HUD se reconnecte seul) au lieu d'empiler des envois qui échouaient tous à la coupure
# (923 « socket.send() raised exception » d'asyncio).
PLAFOND_ENVOIS = 600                         # ~17 s de niveaux audio (30 Hz) : au-delà du chien de garde (10 s)


class OrbBridge:
    def __init__(self, on_command: Callable[[str], Awaitable[None]]) -> None:
        self._on_command = on_command
        self._writers: set[asyncio.StreamWriter] = set()
        self._server: asyncio.AbstractServer | None = None
        self.last: dict[str, Any] = {"t": "state", "state": "idle"}
        self.mic_ok = False
        self._ws: set[Any] = set()
        self._en_attente: dict[Any, int] = {}       # écran → envois lancés et pas encore finis
        # Chaque écran voit SES réponses (4/11) : l'interface du PC (« ») ou une tablette (son identifiant, donné par le
        # relais de tablette.py dans l'en-tête X-Jarvis-Tablette). `cible` = l'écran de la demande en cours.
        self._ecran: dict[Any, str] = {}
        self.cible = ""

    async def start(self) -> None:
        path = socket_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        self._server = await asyncio.start_unix_server(self._client, path=str(path))
        os.chmod(path, 0o600)
        logger.info("pont orbe · %s", path)
        port = int(os.environ.get("JARVIS_UI_WS_PORT", "8767"))
        try:
            from websockets.asyncio.server import serve

            from .uiproxy import process_request

            from .uiproxy import UI_ORIGINS

            # Navigateurs : seulement l'interface locale ; outils sans Origin (None) acceptés.
            self._ws_server = await serve(self._ws_client, "127.0.0.1", port, process_request=process_request,
                                          origins=[None, *UI_ORIGINS])
            logger.info("pont interface · ws://127.0.0.1:%d", port)
        except Exception as exc:  # noqa: BLE001 — l'interface est optionnelle
            logger.warning("pont interface indisponible : %s", exc)
        try:   # page Paramètres : GET/POST /config, /secrets (le relais 8767 n'accepte pas de corps de requête)
            from .reglages_http import demarrer

            demarrer()
        except Exception as exc:  # noqa: BLE001
            logger.warning("routes des paramètres indisponibles : %s", exc)

    async def _ws_client(self, ws: Any) -> None:
        try:
            self._ecran[ws] = str(ws.request.headers.get("X-Jarvis-Tablette") or "")[:40]
        except Exception:  # noqa: BLE001
            self._ecran[ws] = ""
        self._ws.add(ws)
        try:
            await ws.send(json.dumps(self.last, ensure_ascii=False))
            await self._scene_accueil(ws)
            async for _ in ws:  # l'interface ne commande rien : simple écoute
                pass
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._ws.discard(ws)
            self._ecran.pop(ws, None)
            self._en_attente.pop(ws, None)

    async def _scene_accueil(self, ws: Any) -> None:
        """La scène du HUD à la connexion : ses réglages (tous les écrans), puis ses fenêtres (l'écran du PC seulement :
        la tablette ne montre pas ce que le PC affiche). Une scène illisible ne coupe pas la connexion."""
        try:
            from jarvis_core.socle.util import scene

            await ws.send(json.dumps({"t": "media", "kind": "scene_reglages", **scene.reglages()}, ensure_ascii=False))
            if not self._ecran.get(ws) and scene.actif():
                for msg in scene.rejouer():
                    await ws.send(json.dumps(msg, ensure_ascii=False, default=float))
        except Exception:  # noqa: BLE001
            logger.warning("scène : rejeu impossible", exc_info=True)

    async def _commande(self, line: bytes) -> None:
        cmd = line.decode(errors="replace").strip()
        if cmd:
            try:
                await self._on_command(cmd)
            except Exception:  # noqa: BLE001
                logger.exception("commande orbe « %s »", cmd.split(" ", 1)[0])   # jamais les arguments (mot de passe)

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        # 17/11 : un client qui écrit UNE ligne puis ferme aussitôt (script Python, outil) perdait sa ligne : l'accueil
        # lui était écrit d'abord, et l'écriture vers une prise déjà fermée coupait la connexion avant la lecture. On lit
        # donc d'abord ce qui arrive dans les 50 ms, puis on accueille (l'orbe et le HUD, eux, attendent l'accueil).
        try:
            premiere: bytes | None = await asyncio.wait_for(reader.readline(), 0.05)
        except asyncio.TimeoutError:
            premiere = None
        except (ConnectionResetError, BrokenPipeError):
            writer.close()
            return
        if premiere is not None:
            await self._commande(premiere)
            if not premiere:
                writer.close()
                return
        self._writers.add(writer)
        self._write(writer, self.last)
        self._write(writer, {"t": "mic", "ok": self.mic_ok})
        try:
            while line := await reader.readline():
                await self._commande(line)
        except (ConnectionResetError, BrokenPipeError):
            pass  # l'orbe se recharge (redémarrage du shell) : rien d'anormal
        finally:
            self._writers.discard(writer)
            writer.close()

    @staticmethod
    def _write(writer: asyncio.StreamWriter, msg: dict[str, Any]) -> None:
        try:
            writer.write((json.dumps(msg, ensure_ascii=False, default=float) + "\n").encode())
        except Exception:  # noqa: BLE001
            pass

    def emit(self, msg: dict[str, Any]) -> None:
        if msg.get("t") in ("text", "result") and isinstance(msg.get("text"), str):
            from jarvis_core.socle.securite.privacy import scrub_text

            msg = {**msg, "text": scrub_text(msg["text"])}     # textes affichés : IP, clés, proches en brief
            if msg.get("t") == "text" and msg.get("who"):
                from jarvis_core.socle.securite.privacy import brief_active

                if brief_active():
                    msg["who"] = ""
        if msg.get("t") == "state":
            if msg == self.last:
                return
            self.last = msg
        if msg.get("t") == "mic":
            if bool(msg.get("ok")) == self.mic_ok:
                return
            self.mic_ok = bool(msg.get("ok"))
        # Les métriques et les écrans système vont à tous les écrans ; le reste (orbe, chat, outils, fenêtres) à
        # l'écran de la demande en cours seulement : ce que la tablette demande ne s'affiche pas sur le PC, et
        # inversement. L'orbe de la barre et l'overlay (orb.sock) sont ceux du PC.
        commun = msg.get("t") in _COMMUNS
        if commun or not self.cible:
            for w in list(self._writers):
                if w.is_closing():
                    self._writers.discard(w)
                    continue
                self._write(w, msg)
        if self._ws:
            # default=float : les niveaux audio arrivent parfois en numpy.float32.
            data = json.dumps(msg, ensure_ascii=False, default=float)
            for ws in list(self._ws):
                if commun or self._ecran.get(ws, "") == self.cible:
                    if self._en_attente.get(ws, 0) >= PLAFOND_ENVOIS:
                        self._lacher(ws, "ne lit plus")
                        continue
                    self._en_attente[ws] = self._en_attente.get(ws, 0) + 1
                    asyncio.ensure_future(self._ws_send(ws, data))

    @staticmethod
    def _prise_fermee(ws: Any) -> bool:
        """La prise est en fermeture (coupée côté client) : asyncio le sait avant websockets, et chaque écriture
        de plus y était journalisée (« socket.send() raised exception »)."""
        transport = getattr(ws, "transport", None)
        return transport is not None and transport.is_closing()

    def _lacher(self, ws: Any, pourquoi: str) -> None:
        if ws in self._ws:
            self._ws.discard(ws)
            logger.info("pont interface · écran déconnecté (%s)", pourquoi)
            if not self._prise_fermee(ws):
                asyncio.ensure_future(ws.close())

    async def _ws_send(self, ws: Any, data: str) -> None:
        try:
            if ws not in self._ws or self._prise_fermee(ws):
                self._ws.discard(ws)
                return
            await ws.send(data)
        except Exception:  # noqa: BLE001
            self._ws.discard(ws)
        finally:
            if ws in self._en_attente:
                self._en_attente[ws] -= 1

    def has_ui(self) -> bool:
        """Un écran est ouvert (le PC ou une tablette) : les métriques valent la peine d'être calculées."""
        return bool(self._ws)

    def tool(self, name: str, detail: str = "") -> None:
        from jarvis_core.socle.securite.privacy import scrub_text

        # Le détail s'affiche désormais (déploiement de la constellation) : nettoyé comme les textes et les résultats.
        self.emit({"t": "tool", "name": name, "detail": scrub_text(detail)[:80]})

    def state(self, state: str) -> None:
        self.emit({"t": "state", "state": state})

    def bouche(self, f: list[float]) -> None:
        if len(f) == 4:
            self.emit({"t": "bouche", "f": [round(max(0.0, min(1.0, v)), 3) for v in f]})

    def level(self, v: float) -> None:
        self.emit({"t": "level", "v": round(float(max(0.0, min(1.0, v))), 3)})
