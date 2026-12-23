"""DesktopCore — le strict nécessaire du Jarvis de bureau, à la place de l'ancien Orchestrator du HUD (13/10).

Le DesktopAgent (desktop/agent.py) ne se sert que de : `speak`, `voice` (et `voice.cancel`), `handle_user_chat`,
`clients`, `voice_cache` et `is_echo_of_recent_speech`. Le satellite du salon a besoin en plus de l'ingest HTTP
(`salon_ingest`, port 8766), de la passerelle des sessions Claude (`salon_gateway`), du registre des appareils
(`devices`) et de la sortie de la voix vers le Pi (`_maybe_salon_speak` → `salon_speaker`).

Réutilisé tel quel, sans copie :
  - OrchestratorSpeechMixin : speak (voicebox, repli ElevenLabs, voix du persona), écho, voix vers le satellite ;
  - ChatHandlerMixin       : une phrase → Policy Engine → cerveau (JARVIS_AGENT_ONLY), et la parole du Pi.

Laissé à l'ancien monde (JARVIS_LEGACY_CORE=1 le remet) : le WebSocket 8765 du HUD archivé, son authentification
et ses séquences de boot, le superviseur, les intents et le routage sémantique, les surfaces, Mission DEV, la flotte
de machines, les métriques et les alertes (armées à chaque démarrage, jamais déclenchées sur les 7 derniers jours).
Le DesktopCore n'a de sens qu'avec le cerveau Agent SDK seul (JARVIS_BRAIN=agent, JARVIS_AGENT_ONLY=1) : sinon le
Core démarre l'ancien Orchestrator (voir `possible()` et __init__.main).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from .orchestrator_speech import OrchestratorSpeechMixin
from .surfaces.ws.handlers.chat import ChatHandlerMixin

logger = logging.getLogger("jarvis.core")


def possible() -> bool:
    """Le DesktopCore remplace l'Orchestrator : poste bureau, cerveau Agent SDK seul, et pas de retour demandé."""
    from .brain import agent_brain_enabled
    from .desktop.agent import desktop_enabled

    return (os.environ.get("JARVIS_LEGACY_CORE", "").strip() != "1" and desktop_enabled() and agent_brain_enabled()
            and os.environ.get("JARVIS_AGENT_ONLY", "1") == "1")


class DesktopCore(OrchestratorSpeechMixin, ChatHandlerMixin):
    """Voix, chat vers le cerveau, clients (le DesktopAgent), satellite du salon. Rien d'autre."""

    def __init__(self) -> None:
        from jarvis_core.modules.satellites.registre.devices import DeviceRegistry
        from jarvis_core.socle.securite.policy import PolicyEngine
        from jarvis_core.socle.moteur.providers import AIProviderManager

        self.policy = PolicyEngine()                 # le chat passe toujours par la Policy Engine
        self.providers = AIProviderManager()         # mène au cerveau (providers._agent_structured)
        self.clients: set[Any] = set()               # le DesktopAgent s'y ajoute (son « sink »)
        self.auth = None                             # pas de session HUD : la voix du bureau est « local »
        from pathlib import Path

        # satellites : annonces, capacités, sortie audio du Pi ; gardés d'un démarrage à l'autre (satellites.json)
        self.devices = DeviceRegistry(fichier=Path(os.environ.get("JARVIS_SATELLITES_FICHIER")
                                                   or Path.home() / ".config" / "jarvis" / "satellites.json"))
        self.devices.register_local_core()
        self._salon_turn = False                     # un tour venu du Pi (handle_salon_utterance)
        self._tts_output_device_id: str | None = None

        self.voice = None
        try:
            from .voice import VoiceManager

            self.voice = VoiceManager()
            logger.info("Voice Manager prêt · voicebox=%s (sonde différée)", self.voice.client.base)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Voice Manager indisponible : %s", exc)

        self.voice_cache = None
        try:
            from .voice import VoiceCache

            cache = VoiceCache()
            if cache.available:
                self.voice_cache = cache
                logger.info("Cache vocal · %s", cache.status())
            else:
                logger.info("Cache vocal absent (%s) — synthèse seule", cache.last_error)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Cache vocal indisponible : %s", exc)

        self.tts_live = None
        try:
            from .connexions.elevenlabs.client import ElevenLabsLive

            live = ElevenLabsLive()
            if live.available:
                self.tts_live = live
                logger.warning("Repli TTS ElevenLabs ACTIF — consomme des caractères")
            elif live.enabled:
                logger.warning("Repli ElevenLabs demandé mais indisponible : %s", live.last_error)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Repli ElevenLabs indisponible : %s", exc)

    # ── ce que ChatHandlerMixin et OrchestratorSpeechMixin attendent ─────────────────────────────────────────────
    def cmd(self, command: str, **kwargs: Any) -> dict[str, Any]:
        return {"command": command, **kwargs}

    async def broadcast(self, payload: dict[str, Any]) -> None:
        text = json.dumps(payload)
        for client in list(self.clients):
            try:
                await client.send(text)
            except Exception:  # noqa: BLE001
                self.clients.discard(client)

    def _session_user_id(self, ws: Any | None = None) -> str | None:
        return None

    def _session_role(self, ws: Any | None = None) -> str | None:
        return None

    def _say_context(self, ws: Any | None = None) -> dict[str, Any]:
        return {}

    def _bind_output_route(self, ws: Any | None) -> None:
        # Une phrase du bureau répond sur ce PC ; seule une phrase du Pi (handle_salon_utterance) répond sur le Pi.
        self._tts_output_device_id = None

    def _clear_output_route(self) -> None:
        self._tts_output_device_id = None

    async def _publish_component_surface(self, *_a: Any, **_k: Any) -> None:
        return None                                  # les surfaces étaient celles du HUD archivé

    async def _open_intent(self, _ws: Any, cap: Any, text: str) -> None:
        # Jamais atteint en JARVIS_AGENT_ONLY=1 (seul cas où le DesktopCore démarre) : refus explicite plutôt qu'un
        # silence si quelqu'un change la configuration.
        logger.warning("intent %s ignoré : les intents de l'ancien HUD ne tournent pas sous le DesktopCore · « %s »",
                       getattr(cap, "intent", "?"), text[:48])

    # ── démarrage ────────────────────────────────────────────────────────────────────────────────────────────────
    async def start_background(self) -> None:
        from jarvis_core.socle.util.taches import garder_les_taches

        garder_les_taches(asyncio.get_running_loop())
        if self.voice is not None:
            asyncio.ensure_future(self._probe_voice())
        self._start_salon_ingest()
        self._start_tablette()
        self._start_missions()
        self._start_automatisations()
        self._start_messageries()
        # la ronde des agents abandonnés (claude, codex, opencode sans parent) : modules/bureau/systeme/ramassage.py
        from jarvis_core.modules.bureau.systeme import ramassage

        self._ramassage_task = asyncio.ensure_future(ramassage.veiller())

    def _start_missions(self) -> None:
        """Missions (§5.9) : celles qui travaillaient avant l'arrêt reprennent leur session, après la séquence de
        démarrage (JARVIS_MISSIONS_DELAI_S). Filet : le premier appel de l'outil `mission` fait la même reprise."""
        try:
            from .brain import missions

            self._missions_task = asyncio.ensure_future(missions.au_demarrage())
        except Exception as exc:  # noqa: BLE001 — une reprise ratée ne bloque jamais le démarrage
            logger.info("missions : reprise non branchée (%s)", exc)

    def _start_automatisations(self) -> None:
        """Le planificateur des automatisations (étape 8B, automatisation/planificateur.py) : coupé par défaut
        (JARVIS_AUTOMATISATIONS) ; coupé, rien n'est importé ni démarré."""
        try:
            from .automatisation import planificateur

            planificateur.demarrer()
        except Exception as exc:  # noqa: BLE001 — jamais bloquant au démarrage
            logger.info("automatisations : planificateur non branché (%s)", exc)

    def _agent(self) -> Any:
        return next((getattr(c, "_agent", None) for c in self.clients if hasattr(c, "_agent")), None)

    def _start_tablette(self) -> None:
        """La tablette murale (tablette.py) : même chemin que le Pi pour une phrase dite ; une phrase tapée va au
        cerveau ; la voix revient à la tablette. Réglage appareils.tablette."""
        if os.environ.get("JARVIS_TABLETTE", "1").strip().lower() in ("0", "false", "non", "off"):
            return
        try:
            from jarvis_core.modules.satellites.android import tablette

            async def annoncer(message: str) -> None:
                """Le code d'appairage : une notification du bureau (visible interface fermée), et l'interface."""
                import shutil

                if shutil.which("notify-send"):
                    proc = await asyncio.create_subprocess_exec(
                        "notify-send", "-a", "Jarvis", "-u", "critical", "-t", "120000", "Jarvis · tablette murale", message,
                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                    await proc.wait()
                await self.broadcast(self.cmd("display_notification", message=message, level="info", duration=120.0))

            async def texte(phrase: str, device_id: str) -> None:
                """Une phrase de la tablette (dite puis transcrite, ou tapée) : un tour du VRAI Jarvis, celui du
                bureau (DesktopAgent) ; sa voix sort sur la tablette."""
                agent = self._agent()
                if agent is not None:
                    await agent.tour_tablette(phrase, device_id)

            async def commande(c: str) -> None:
                """Un clic dans l'interface de la tablette (orbe, « Réessayer » de la télé) : comme sur le PC."""
                agent = self._agent()
                if agent is not None:
                    await agent.on_command(c)

            def niveau(v: float) -> None:
                agent = self._agent()
                if agent is not None:
                    agent.bridge.level(v)

            def ecran(device_id: str, etat: str) -> None:
                """La tablette se réveille : son interface (et elle seule) passe dans cet état."""
                agent = self._agent()
                if agent is not None:
                    agent.bridge.cible = device_id
                    agent.bridge.state(etat)

            asyncio.ensure_future(tablette.demarrer(self.handle_salon_utterance, devices=self.devices, annoncer=annoncer,
                                                    texte=texte, commande=commande, niveau=niveau, ecran=ecran,
                                                    replique=lambda ev: self.voice_cache.play(ev, user_role="admin")
                                                    if self.voice_cache is not None else None))
        except Exception:  # noqa: BLE001 — la tablette ne bloque jamais le démarrage
            logger.warning("tablette murale non démarrée", exc_info=True)

    def _start_messageries(self) -> None:
        """Les bots Telegram et Discord (messageries/) : chacun attend son jeton et l'identifiant du propriétaire, puis
        se connecte. Un message du propriétaire est un tour du téléphone (demande distante, réponse en texte, rien à
        la maison, aucune action critique), mené par le DesktopAgent."""
        try:
            from . import messageries

            async def tour(texte: str) -> str:
                agent = self._agent()
                if agent is None:
                    return "Je ne suis pas encore prêt, réessaie dans un instant."
                return await agent.tour_telephone(texte)

            messageries.demarrer(tour)
        except Exception as exc:  # noqa: BLE001 — un bot en panne ne bloque jamais le démarrage
            logger.info("messageries non démarrées (%s)", exc)

    async def _probe_voice(self) -> None:
        try:
            await self.voice.probe()
        except Exception as exc:  # noqa: BLE001
            logger.info("sonde voicebox : %s", exc)

    def _start_salon_ingest(self) -> None:
        """La voix du Pi : HTTP Pi → Core (loopback :8766, nginx proxifie /v1/salon/, /v1/devices/, /v1/gateway/).
        Même branchement que l'Orchestrator (orchestrator_lifecycle._start_salon_ingest)."""
        try:
            from jarvis_core.modules.satellites.satellite_salon import salon_gateway
            from jarvis_core.modules.satellites.satellite_salon.salon_ingest import start_salon_ingest

            async def speak(texte: str) -> None:
                ev = await self.speak(texte, user_id="local")
                if ev:
                    await self.broadcast(ev)

            async def notify(message: str, level: str) -> None:
                await self.broadcast(self.cmd("display_notification", message=message, level=level, duration=8.0))

            async def gateway(method: str, path: str, client: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
                return await salon_gateway.traiter(method, path, client, data, speak=speak, notify=notify)

            async def telephone(texte: str) -> str:
                """Un tour tapé sur le téléphone (telephone.py) : mené par le DesktopAgent, réponse en texte."""
                agent = self._agent()
                if agent is None:
                    return "Je ne suis pas encore prêt, réessaie dans un instant."
                return await agent.tour_telephone(texte)

            async def parler(texte: str, device_id: str) -> bool:
                """Dire une phrase dans une pièce (routage.py) : la voix part sur la sortie son de cet appareil."""
                if device_id == "nuc-main":
                    ev = await self.speak(texte, user_id="local")
                    if ev:
                        await self.broadcast(ev)
                    return True
                avant = self._tts_output_device_id
                self._tts_output_device_id = device_id
                try:
                    ev = await self.speak(texte, user_id="local")
                finally:
                    self._tts_output_device_id = avant
                return bool(ev and ev.get("type") == "tts_audio")

            from jarvis_core.modules.satellites.registre import routage

            routage.parler = parler
            start_salon_ingest(asyncio.get_running_loop(), self.handle_salon_utterance, devices=self.devices,
                               gateway=gateway, telephone=telephone)
        except Exception:  # noqa: BLE001
            logger.warning("salon ingest non démarré", exc_info=True)
