"""Jarvis sur le bureau, sans HUD — le Core parle et écoute lui-même.

  micro ─► « Hey Jarvis » (openwakeword) ─► capture jusqu'au silence
        ─► ElevenLabs Scribe ─► handle_user_chat ─► tts_audio ─► pw-play
  orbe Omarchy ◄─ OrbBridge (état + niveau sonore)

Le client de bureau est un « HUD sans écran » : un objet `send()` enregistré
dans `orch.clients`, qui reçoit exactement ce que le HUD React recevait et
l'exécute localement (son, état d'orbe, notification).

Conversation : après chaque réponse, JARVIS_FOLLOWUP_S secondes (défaut 20)
d'écoute sans mot de réveil. Pendant qu'il parle, « Hey Jarvis » le coupe si le micro
est sans écho (sauf dans une phrase où il dit son nom) ; sinon c'est le barge-in (JARVIS_BARGE_VAD).
Pendant une réponse longue, il dit en une phrase ce qu'il fait. « Dictée »
écrit la phrase suivante dans la fenêtre active (wtype).

Activation : ``JARVIS_DESKTOP=1``. Variables :
  JARVIS_WAKE_THRESHOLD   score openwakeword (défaut 0.5)
  JARVIS_BARGE_THRESHOLD  score pour le couper par « Jarvis » pendant qu'il parle (défaut : le seuil normal avec
                          le micro sans écho ; sans lui, le réveil n'est pas écouté pendant qu'il parle)
  JARVIS_FOLLOWUP_S       fenêtre de suite sans mot de réveil (défaut 20, 0 = off)
  JARVIS_MIC_DEVICE       nom/index sounddevice (défaut : périphérique par défaut)
  JARVIS_STT_LANGUAGE     défaut « fr »
  JARVIS_BARGE_VAD        1 = le couper à la voix pendant qu'il parle, sans mot de réveil
                          (défaut 0 ; détection dans barge.py, journaux « barge · »)
  JARVIS_BARGE_HOLD_S     après la pause des enceintes, temps d'écoute avant de trancher (défaut 0.5 ; les
                          JARVIS_BARGE_HOLD_GRACE_S premières secondes, 0.12, sont la queue du tampon audio)
  JARVIS_ENDPOINT_VAD     1 = Silero décide de la fin de parole, le volume en secours (défaut 0, cf. endpoint.py)
  JARVIS_END_SILENCE      silence de fin de phrase quand la voix a baissé (défaut 1.0) ; JARVIS_END_SILENCE_MAX
                          (1.5) quand elle s'est arrêtée en plein niveau ; JARVIS_ENDPOINT_PROB_WAKE (0.2) :
                          Silero demandé juste après « Hey Jarvis » (cf. endpoint.py)
  JARVIS_SPEAKER_ID       1 = qui parle ? par empreinte vocale locale, avant la transcription : voix inconnue,
                          autre IA ou son propre écho ignorés (défaut 0, cf. voice/speaker_id.py)
  JARVIS_WAKE_VERIFY      1 = double vérification du réveil : la phrase transcrite doit contenir « Jarvis » (défaut 1)
  JARVIS_CAPTURE_MAX_S    plafond d'une phrase (défaut 60 ; 15 avant le 2/11)
  JARVIS_STT_SEGMENT_S    phrase longue : transcrite par morceaux de N s coupés sur une pause (défaut 12, 0 = off ;
                          jamais avec l'empreinte vocale active : rien ne sort avant de savoir qui parle)
  JARVIS_SUITE_VAD        1 = la fenêtre de suite ne s'ouvre que sur une voix confirmée par Silero (défaut 1 ;
                          0 ou Silero absent = énergie) ; JARVIS_SUITE_PROB (0.6)
  JARVIS_CALL_MAX_S       délai maximal d'un appel WhatsApp en mode « seul le réveil » (défaut 7200)

L'écoute est UNE machine à états (boucle/ecoute.py, 2/11) : `self._etat` dit la phase (idle, listening, thinking,
speaking, interrupting, followup, call) ; chaque évènement passe par `_ecoute()` / `_ecoute_async()`, qui applique les
effets rendus par la machine. Les anciens indicateurs (`_capturing`, `_barge_pending`, `_coupure_finale`,
`_media_playing`, `_speaking_until`, `_followup_until`, `_aec`) sont des propriétés lues dans cet état.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
from pathlib import Path
import logging
import os
import re
import signal
import subprocess
from collections import deque
import tempfile
import threading
import time
import wave
from typing import Any

import numpy as np

from ..boucle.coupure import (PROTECTED_TOOLS, BargeDetector, VerifCoupure, barge_enabled, coupure_nette, looks_like_echo,
                    plan_parole, texte_entendu)
from ..boucle import ecoute
from ..boucle import fin_de_parole as endpoint
from ..surfaces.bridge import OrbBridge
from ..boucle.gardes import BRIEF_FIXES, addressed_to_brief
from ..boucle import journal_voix as voixlog
from ..boucle import micro
from ..boucle.micro import MicHealth, watchdog_enabled
from jarvis_core.socle.util.texte import plier
from jarvis_core import canaux

logger = logging.getLogger("jarvis.desktop")

# Visite guidée (présentation) : pause minimale entre deux étapes, et temps laissé pour lire la dernière fenêtre apparue.
PAUSE_ETAPE_S = float(os.environ.get("JARVIS_BRIEF_PAUSE_S", "4"))
LECTURE_S = float(os.environ.get("JARVIS_BRIEF_LECTURE_S", "5"))

RATE = 16000
BLOCK = 1280  # 80 ms — taille attendue par openwakeword
_STATE_MAP = {"processing": "thinking", "responding": "speaking", "standby": "idle"}

# Ce que Jarvis dit pendant qu'il travaille, par outil (suffixe du nom MCP).
# Les outils instantanés (fenêtres, volume…) n'ont pas de phrase.
# Varier : la même phrase à chaque attente sonne comme un robot qui récite.
_STILL_WORKING_LINES = [
    "Un instant.", "Je regarde ça.", "Laissez-moi vérifier.", "Je m'en occupe.", "Deux secondes.",
    "Je rassemble tout ça.", "C'est en cours.", "Je vous prépare ça.", "Voyons voir…", "Presque prêt.",
]

_NARRATION = {
    "screen_look": "Je regarde votre écran.",
    "house_devices": "Je consulte la maison.",
    "house_command": "Je m'en occupe dans la maison.",
    "house_service": "Je m'en occupe dans la maison.",
    "plex_search": "Je cherche dans Plex.",
    "plex_play": "Je lance la lecture.",
    "plex_server": "J'interroge le serveur.",
    "WebSearch": "Je cherche sur internet.",
    "WebFetch": "Je lis la page.",
    "note_search": "Je fouille dans vos notes.",
    "note_read": "Je relis vos notes.",
    "claude_prompt": "Je vous rédige ce prompt.",
    "satellite": "Je prends des nouvelles du satellite du salon.",
}
# Pendant le brief, sans « Hey Jarvis », seules ces phrases sont prises (le reste = bruit de la pièce).
_TOUR_CONTROL = re.compile(r"\b(pause|stop|arrete|attends?|attendez|reprends?|continue|la suite|suivant|fin du brief|"
                           r"mode bureau|tais-toi|silence)\b")
# 2/11 : plus de coupure au volume seul (JARVIS_BARGE_RMS supprimé, défaut 2) : seule la coupure Silero (barge.py) coupe.
_BRIEF_ADDRESSED = re.compile(r"jarvis|friday|fraida|fraide|brief|projet")   # pendant le brief : c'est bien à lui qu'on parle
# Mots de pause (journal de la coupure) ; la décision est dans ecoute.classer.
_HOLD_RX = re.compile(
    r"(?:jarvis\W*)?(?:attends?|attendez|une seconde|chut|pause|stop|arrete(?:-toi)?|tais-toi|silence)"
    r"(?:\W*(?:jarvis|s'il te plait|stp))?\W*"
)
_NARRATION_AFTER_S = 3.0     # rien à dire sur une réponse rapide
_NARRATION_GAP_S = 7.0       # jamais deux phrases collées
_STILL_WORKING_S = 12.0      # filet : silence trop long sans outil parlant

# Fin de conversation (« merci », « c'est tout »…) et mots de pause : ecoute.classer (machine à états).
_RING_BLOCS = 25            # 2 s toujours gardés : le mot de réveil part avec la phrase (double vérification)
_BARGE_PRE_BLOCS = 14       # ~1,1 s avant le candidat + 0,5 s de vérification ≈ 1,6 s de pré-tampon (Cindy)


def _wake_verify() -> bool:
    return os.environ.get("JARVIS_WAKE_VERIFY", "1").strip() != "0"


REVEILS_GARDES = 8


def _garder_reveil(wav: bytes) -> None:
    """Diagnostic du 10/11 : les derniers sons d'un réveil resté sans suite, sur la machine seulement
    (~/.local/state/jarvis/reveils), pour savoir ce que le micro a vraiment entendu. Les plus anciens partent."""
    try:
        d = Path.home() / ".local/state/jarvis/reveils"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        (d / f"{time.strftime('%Y%m%d-%H%M%S')}.wav").write_bytes(wav)
        for f in sorted(d.glob("*.wav"))[:-REVEILS_GARDES]:
            f.unlink()
    except OSError:
        pass


def _reveil_attente_s() -> float:
    """Après « Hey Jarvis » sans rien d'autre : le silence toléré avant de vérifier le réveil et de répondre « Oui ? »."""
    try:
        return max(1.0, min(5.0, float(os.environ.get("JARVIS_REVEIL_ATTENTE_S", "2.5"))))
    except ValueError:
        return 2.5


def _capture_max_s() -> float:
    try:
        return float(os.environ.get("JARVIS_CAPTURE_MAX_S") or 60.0)
    except ValueError:
        return 60.0


def _segment_s() -> float:
    try:
        return float(os.environ.get("JARVIS_STT_SEGMENT_S") or 12.0)
    except ValueError:
        return 12.0
_DICTATE_RX = re.compile(r"^(?:jarvis\W*)?(?:mode |passe en |prends? en )?dict(?:ee|e|er|ez)\b")


def _tool_detail(args: dict) -> str:
    """Le détail lisible d'un appel d'outil, pour la légende de l'interface."""
    for k in ("query", "title", "phrase", "name", "app", "repo", "url", "target", "action", "site"):
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            site = args.get("site")
            return f"{site} · {v.strip()}" if site and k != "site" else v.strip()
    return ""


def _fold(text: str) -> str:
    t = plier(text)
    return re.sub(r"[^\w' -]", "", t).strip()


def desktop_enabled() -> bool:
    return os.environ.get("JARVIS_DESKTOP", "").strip() == "1"


async def _whatsapp_keeper() -> None:
    """La veille WhatsApp, importée hors de la boucle : whatsapp_tools charge le SDK Claude (~0,9 s), qui ne doit
    retarder ni « Jarvis bureau prêt » ni le pont de l'interface (cahier des charges §5.6, étage 4)."""
    import importlib

    whatsapp_tools = await asyncio.to_thread(importlib.import_module, "jarvis_core.modules.communication.messages.whatsapp_tools")
    await whatsapp_tools.keeper()


def _have_mic() -> bool:
    """Une vraie source PipeWire est-elle là ? Ni un moniteur de sortie, ni la source virtuelle « sans écho »
    (jarvis_aec_source existe même webcam débranchée : elle livre alors du silence). JARVIS_MIC_REQUIRED (bout de
    nom, ex. « LGE_AN-VC500 ») : ce micro-là précisément doit être présent."""
    try:
        out = subprocess.run(
            ["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=5
        ).stdout
    except Exception:  # noqa: BLE001
        return False
    names = [cols[1] for cols in (line.split("\t") for line in out.splitlines()) if len(cols) > 1]
    real = [n for n in names if ".monitor" not in n and not n.startswith("jarvis_aec")]
    required = os.environ.get("JARVIS_MIC_REQUIRED", "").strip()
    return any(required in n for n in real) if required else bool(real)


def _wav_bytes(pcm: np.ndarray) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.astype(np.int16).tobytes())
    return buf.getvalue()


def _envelope(wav: bytes, fps: int = 30) -> list[float]:
    """RMS normalisé par tranche de 1/fps s — anime l'orbe pendant la parole."""
    with wave.open(io.BytesIO(wav)) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if sw != 2:
        return []
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    step = max(1, sr // fps)
    n = len(x) // step
    if n == 0:
        return []
    rms = np.sqrt((x[: n * step].reshape(n, step) ** 2).mean(axis=1))
    peak = float(np.percentile(rms, 95)) or 1.0
    return list(np.clip(rms / peak, 0.0, 1.0))


async def _playerctl(*args: str) -> str:
    """playerctl (lecteurs MPRIS du PC : navigateur, Spotify…) ; « » s'il est absent ou muet."""
    try:
        proc = await asyncio.create_subprocess_exec("playerctl", *args, stdout=asyncio.subprocess.PIPE,
                                                    stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), 4)
        return out.decode(errors="replace").strip()
    except (OSError, asyncio.TimeoutError):
        return ""


def _enrolling() -> bool:
    """Une empreinte vocale s'enregistre (voice_enroll) : aucun commentaire ne doit se mêler à la voix captée."""
    from ..voice import speaker_id

    return speaker_id.TAP is not None


class _DesktopSink:
    """Se fait passer pour une connexion HUD auprès de l'orchestrateur."""

    remote_address = ("desktop", 0)

    def __init__(self, agent: "DesktopAgent") -> None:
        self._agent = agent

    async def send(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except (TypeError, ValueError):
            return
        await self._agent.on_core_message(msg)


def _repond_deja() -> bool:
    """La vraie réponse a commencé à se dire (parole anticipée) : plus de commentaire d'attente par-dessus."""
    from ..boucle import parole_anticipee as phrases

    p = phrases.du_tour()
    return p is not None and p.a_parle


def _tour_on() -> bool:
    """Brief en cours : seule « Hey Jarvis » l'interrompt (pas les bruits de la pièce)."""
    from jarvis_core.modules.corps.soi import presentation

    from jarvis_core.modules.famille.personas import recette_tools
    from jarvis_core.modules.famille.personas import seance_tools

    return presentation.tour_running() or recette_tools.en_cours() or seance_tools.en_cours()


_VISUAL_TOOLS = {"recette", "seance", "sentinelle", "gmail", "agenda", "document", "spreadsheet", "capabilities", "youtube_play", "flight_map", "plex_library", "documentary", "revision", "quiz",
                 "self_overview", "home_overview", "weather", "ichivol", "autark", "deploy", "project_brief", "vps_health", "camera_look", "who_is_there", "face_enroll", "camera_live", "camera_scan", "social", "diagram", "project_diagrams", "satellite"}


class _MicSilent(Exception):
    """(Avant le 2/11) silence numérique → réouverture du flux. Plus levée : le silence est signalé une fois, et le flux
    n'est rouvert que si les périphériques changent (défaut 5)."""


def _sources() -> tuple[str, tuple[str, ...]]:
    """(source par défaut, sources PipeWire hors moniteurs) : sa variation dit qu'un périphérique a changé."""
    def run(*args: str) -> str:
        try:
            return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5).stdout
        except Exception:  # noqa: BLE001
            return ""
    defaut = run("get-default-source").strip()
    noms = tuple(sorted(cols[1] for cols in (line.split("\t") for line in run("list", "short", "sources").splitlines())
                        if len(cols) > 1 and ".monitor" not in cols[1]))
    return defaut, noms


LATENCE = Path.home() / ".local/state/jarvis/latence.jsonl"


def _tour_etiquette() -> dict[str, str]:
    """L'identifiant du tour pour la ligne de latence (socle/util/tour.py) ; vide tant que memoire.traces est coupé."""
    from jarvis_core.socle.util import tour

    return tour.etiquette()


def _noter_latence(tour: dict) -> None:
    """Un tour mesuré (13/10) : origine (voix, clavier), fin de phrase → texte, → réponse prête, → voix, nombre d'outils.
    Une ligne JSON par tour, pour comparer avant et après chaque étape de la refonte. Jamais bloquant."""
    try:
        LATENCE.parent.mkdir(parents=True, exist_ok=True)
        with LATENCE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": round(time.time(), 1), **tour}, ensure_ascii=False) + "\n")
    except OSError:
        pass


class DesktopAgent:
    # L'état de l'écoute (ecoute.Etat, immuable) : une valeur par défaut de classe, pour les agents de test créés sans
    # __init__. Le verrou sérialise les transitions venues du fil du micro et de la boucle.
    _etat: ecoute.Etat = ecoute.Etat()
    _verrou_ecoute = threading.Lock()
    loop: asyncio.AbstractEventLoop | None = None
    _tour_interne = False       # le tour en cours vient de Jarvis lui-même (brief, rituel) : il attend un blanc pour parler
    _dit_par_la_voix = False    # la phrase du Core est dite en ce moment par la voix à part
    _voix_pipecat: Any = None   # la prise de la voix Pipecat (boucle/pipecat/prise.py) quand JARVIS_VOIX=pipecat

    def __init__(self, orch: Any) -> None:
        self.orch = orch
        from . import diagnostic   # Paramètres › Diagnostic lit l'état vivant de l'écoute (sans le toucher)

        diagnostic.brancher(self)
        self.sink = _DesktopSink(self)
        self.bridge = OrbBridge(self.on_command)
        self.loop: asyncio.AbstractEventLoop | None = None
        self._player: asyncio.subprocess.Process | None = None
        self._play_lock = asyncio.Lock()
        self._play_env: list[float] | None = None   # enveloppe de la phrase jouée + position (corrélation d'écho)
        self._play_pos = 0.0
        self._recent_said: deque[tuple[float, str]] = deque(maxlen=8)   # ses 8 dernières phrases (écho de la queue)
        self._plan: Any = None                # plan de la phrase lue (barge.plan_parole : grâces, garde du nom)
        self._etat = ecoute.Etat()
        self._ptt = threading.Event()         # effet « ecouter » : le fil du micro lance la capture demandée
        self._raz_reveil = threading.Event()  # effet « raz_reveil » : le tampon d'openWakeWord est vidé
        self._reouvrir = threading.Event()    # un périphérique a changé alors que le micro était muet : flux rouvert
        self._barge_pre: list[np.ndarray] = []
        self._cancel_listen = threading.Event()
        self.wake_enabled = os.environ.get("JARVIS_WAKE", "1") != "0"
        self._turn: asyncio.Task | None = None
        # Conversation continue
        self.followup_s = float(os.environ.get("JARVIS_FOLLOWUP_S", "20"))
        # Commentaires pendant une réponse longue
        self._turn_t0 = 0.0
        self._last_narr = 0.0
        # Phrases d'attente selon la situation (boucle/attente.py) : type de demande, outils lancés, lents en cours.
        self._situation = "question"
        self._outils_tour: list[str] = []
        self._lents_en_cours: set[str] = set()
        self._recents_att: list[str] = []         # 3 dernières phrases d'attente dites : jamais deux fois de suite
        self._narr_said: set[str] = set()
        self._narrating = False
        # Dictée : la prochaine capture est écrite, pas envoyée au cerveau
        self._dictate_next = False
        self._last_reply = ""
        self._nudges = 0
        self._nudge_h = None
        self._gest_seen: dict[str, float] = {}   # dernier geste vu (confirmation pendant le brief)
        self._mic_health = MicHealth()    # silence numérique, débordements, lecture bloquée (micro.py)
        self._mic_open = False
        self._player_flux = False         # la phrase en cours est jouée en flux continu (journal de la voix)
        self._obj_busy = False            # une analyse d'objet (caméra en direct) est en cours
        self._t_said = self._t_heard = self._t_reply = 0.0   # chrono de latence
        # Barge-in à la voix (JARVIS_BARGE_VAD=1, cf. barge.py)
        self.barge_on = barge_enabled()
        self._barge_rms = self._barge_echo = 0.0   # niveau micro et écho au moment du candidat
        self._coupure_hint = ""           # consigne interne : ce qui a été entendu avant la coupure (une fois)
        self._coupure_hint_t = 0.0
        self._lecteur = None              # LecteurFlux de la phrase en cours (voix en flux), sinon None
        self._player_paused = False
        self._speech_gen = 0              # +1 à chaque interruption : l'audio d'avant ne joue plus
        self._protected: set[str] = set() # outils protégés en cours (ne pas abandonner)
        self._speaking_text = ""          # ce que Jarvis est en train de dire (garde anti-écho)
        # Tour tapé sur le téléphone (telephone.py) : la réponse part en texte, rien n'est dit ni montré à la maison.
        self._telephone: asyncio.Future | None = None

    # ── l'écoute : la machine à états (boucle/ecoute.py) ───────────────
    # Ce que les anciens indicateurs disaient, lu dans l'état de la machine.
    @property
    def _capturing(self) -> bool:
        """On l'écoute (capture demandée, en cours ou en transcription) : rien ne parle par-dessus."""
        return self._etat.phase == "listening"

    @property
    def _barge_pending(self) -> bool:
        """Une coupure de parole est en vérification, en capture ou en transcription."""
        e = self._etat
        return e.phase == "interrupting" or (e.phase == "listening" and e.declencheur == "barge")

    @property
    def _coupure_finale(self) -> bool:
        """La voix a été coupée pour de bon par la coupure de parole ; il écoute ce qui suit."""
        e = self._etat
        return e.phase == "listening" and e.declencheur == "barge"

    @property
    def _media_playing(self) -> bool:
        """Vidéo de l'interface ou appel WhatsApp : seul « Hey Jarvis » est écouté."""
        return self._etat.media or self._etat.appel_jusqu is not None

    @property
    def _speaking_until(self) -> float:
        """Jusqu'à quand sa voix est dans le micro (sa phrase + la queue d'écho)."""
        e = self._etat
        return float("inf") if e.phase in ecoute.VOIX else e.fin_voix + ecoute.QUEUE_VOIX_S

    @property
    def _followup_until(self) -> float:
        e = self._etat
        return float(e.echeance or 0.0) if e.phase == "followup" else 0.0

    @property
    def _aec(self) -> bool:
        return self._etat.aec

    def _reduire(self, ev: Any) -> list[ecoute.Effet]:
        with DesktopAgent._verrou_ecoute:
            avant = self._etat
            self._etat, effets = ecoute.reduire(avant, ev)
        if self._etat.phase != avant.phase:
            logger.debug("écoute · %s → %s (%s)", avant.phase, self._etat.phase, type(ev).__name__)
        return effets

    def _ecoute(self, ev: Any) -> list[ecoute.Effet]:
        """Un évènement, depuis n'importe quel fil : les effets qui touchent la voix ou le cerveau partent sur la boucle."""
        effets = self._reduire(ev)
        for e in effets:
            self._effet(e)
        return effets

    async def _ecoute_async(self, ev: Any) -> list[ecoute.Effet]:
        """Un évènement depuis la boucle : les effets sont exécutés DANS L'ORDRE, attendus un par un."""
        effets = self._reduire(ev)
        for e in effets:
            if e.nom == "arreter_voix":
                self._speech_gen += 1
                await self.stop_speaking()
            elif e.nom == "interrompre":
                if not self._protege():
                    await self._interrupt_brain()
            elif e.nom == "noter_entendu":
                self._noter_coupure()
            elif e.nom == "pause_voix":
                self._pause_player()
            elif e.nom == "reprendre_voix":
                self._resume_player()
            elif e.nom == "ouvrir_suite":
                self._open_followup()
            elif e.nom == "faire_taire":
                from jarvis_core.modules.corps.soi import presentation

                presentation.tour_pause()
            elif e.nom == "reveille":
                self.bridge.emit({"t": "woke"})
            else:
                self._effet(e)
        return effets

    def _protege(self) -> bool:
        """Une action protégée tourne (PROTECTED_TOOLS) : la voix se coupe, mais le cerveau n'est pas abandonné."""
        turn = getattr(self, "_turn", None)
        return bool(getattr(self, "_protected", None)) and turn is not None and not turn.done()

    def _sur_boucle(self, fn: Any, *args: Any) -> None:
        """Appeler `fn` sur la boucle du Core : tout de suite si on y est, sinon par call_soon_threadsafe."""
        try:
            courante = asyncio.get_running_loop()
        except RuntimeError:
            courante = None
        if courante is not None and (self.loop is None or courante is self.loop):
            fn(*args)
        elif self.loop is not None:
            self.loop.call_soon_threadsafe(fn, *args)

    def _effet(self, e: ecoute.Effet) -> None:
        n = e.nom
        if n == "journal":
            voixlog.log("ecoute", declencheur=e.declencheur, verdict=e.verdict, ms=e.duree_ms, car=e.car, phase=e.phase)
        elif n == "ecouter":
            ptt = self.__dict__.get("_ptt")
            if ptt is not None:
                ptt.set()
        elif n == "annuler_capture":
            cl = self.__dict__.get("_cancel_listen")
            if cl is not None:
                cl.set()
        elif n == "raz_reveil":
            rz = self.__dict__.get("_raz_reveil")
            if rz is not None:
                rz.set()
        elif n == "armer_echeance":
            self._sur_boucle(self._minuterie, e.at, self._expire_followup)
        elif n == "armer_appel":
            self._sur_boucle(self._minuterie, e.at, lambda: self._fin_appel_delai())
        elif n == "arreter_voix":
            self._speech_gen = self.__dict__.get("_speech_gen", 0) + 1
            self._sur_boucle(lambda: asyncio.ensure_future(self.stop_speaking()))
        elif n == "pause_voix":
            self._sur_boucle(self._pause_player)
        elif n == "reprendre_voix":
            self._sur_boucle(self._resume_player)
        elif n == "noter_entendu":
            self._sur_boucle(self._noter_coupure)
        elif n == "interrompre":
            self._sur_boucle(lambda: None if self._protege() else asyncio.ensure_future(self._interrupt_brain()))
        elif n == "faire_taire":
            from jarvis_core.modules.corps.soi import presentation

            self._sur_boucle(presentation.tour_pause)
        elif n == "ouvrir_suite":
            self._sur_boucle(self._open_followup)
        elif n == "reveille":
            bridge = self.__dict__.get("bridge")
            if bridge is not None:
                self._sur_boucle(bridge.emit, {"t": "woke"})
        # « envoyer » et « accuser_reveil » : rendus à l'appelant (_transcribe_and_chat), qui les exécute lui-même.

    def _minuterie(self, at: float, fn: Any) -> None:
        loop = self.loop
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
        loop.call_later(max(0.0, at - time.monotonic()) + 0.01, fn)

    def _fin_appel_delai(self) -> None:
        avant = self._etat.appel_jusqu
        self._ecoute(ecoute.AppelFin(time.monotonic(), delai=True))
        if avant is not None and self._etat.appel_jusqu is None:
            logger.warning("appel : délai maximal atteint, l'écoute normale reprend")
            voixlog.log("call_timeout")

    async def _activer(self, declencheur: str) -> None:
        """Écoute directe demandée (clic « listen », geste ✌️) : la machine décide (2e clic = annulé)."""
        await self._ecoute_async(ecoute.Activer(declencheur, time.monotonic()))

    # ── démarrage ───────────────────────────────────────────────────────
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        await self.bridge.start()
        self.orch.clients.add(self.sink)
        from ..brain import agent_brain_enabled

        if agent_brain_enabled():
            # Les outils du cerveau (omarchy_tools et ses renvois de brain/) sont importés AVANT le fil du micro : sinon
            # ce fil (_tour_on → recette_tools) et ce démarrage importaient le même module en même temps, et l'un des
            # deux recevait un module à moitié chargé (« cannot import name RECETTE_TOOLS », démarrage raté, 4/11).
            from jarvis_core.socle.moteur import moteur as _moteur  # noqa: F401
            # Depuis l'étape 6A, importer omarchy_tools ne charge plus les outils : le registre charge les modules
            # actifs à la première lecture du catalogue. Lu ici, donc toujours avant le fil du micro.
            from jarvis_core.brain import omarchy_tools as _outils

            _outils.TOOLS  # noqa: B018
        from .. import boucle

        if boucle.moteur() == boucle.PIPECAT:
            await self._brancher_voix_pipecat()       # la voix tourne à part (boucle/pipecat) : pas de micro ici
        else:
            threading.Thread(target=self._mic_thread, name="jarvis-mic", daemon=True).start()

        if agent_brain_enabled():
            from jarvis_core.socle.moteur.moteur import choisir_moteur   # contrat moteur : par défaut AgentBrain, inchangé

            choisir_moteur().on_tool = lambda name, args: self._emit(self._on_tool, name, args)
            choisir_moteur().on_tool_result = lambda name, text: self._emit(self._on_tool_result, name, text)
        from jarvis_core.socle.util import ui_hook
        from ..surfaces import uifeed

        ui_hook.emit = self.bridge.emit
        ui_hook.announce = self.announce
        ui_hook.say = self._say_now
        ui_hook.busy = self._busy
        ui_hook.playing = lambda: self._player is not None
        ui_hook.standby = self.standby
        ui_hook.warm_translations = self._warm_cache_translations
        self._warm_cache_translations()
        ui_hook.call_soon = lambda fn: self.loop.call_soon_threadsafe(fn) if self.loop is not None else None
        ui_hook.call_mode = self._set_call_mode
        ui_hook.prompt = lambda text: self._emit(asyncio.ensure_future, self._prompt_when_free(text))
        ui_hook.cue = lambda event, bindings=None: asyncio.ensure_future(self.say_cached(event, bindings))
        from .proactive import Proactive

        asyncio.ensure_future(uifeed.run(self.bridge))

        asyncio.ensure_future(Proactive(self).run())
        from jarvis_core.modules.memoire.graphe import sources as sources_graphe

        asyncio.ensure_future(sources_graphe.demarrer())   # mails, appels et missions dans le graphe
        from jarvis_core.modules.monde.veille import sources as sources_veille

        asyncio.ensure_future(sources_veille.demarrer())   # menaces : réseau, journaux, certificats, failles
        from ..surfaces import mcp_acces

        asyncio.ensure_future(mcp_acces.demarrer())       # accès MCP des autres sessions Claude (fermé sans JARVIS_MCP_TOKEN)
        from jarvis_core.socle.moteur import competence

        # La compétence « jarvis », liée chez chaque agent installé, comme celle d'Omarchy (JARVIS_COMPETENCE=0 la coupe).
        asyncio.ensure_future(asyncio.to_thread(competence.publier_au_demarrage))
        from .wa_approvals import WaApprovals

        asyncio.ensure_future(WaApprovals(self).run())   # approbations Autark → WhatsApp (OK / NON)
        from ..brain import memory_feed

        asyncio.ensure_future(_whatsapp_keeper())         # connexion de veille à WhatsApp : les téléchargements vont dans ~/Downloads
        from jarvis_core.socle.util import workspaces

        asyncio.ensure_future(workspaces.track())         # quel bureau a le focus : « tu t'en sers » ou non
        # Écran de démarrage coché, « Redémarrage effectué », reprise des travaux d'avant l'arrêt (desktop/cycle.py)
        from . import cycle

        asyncio.ensure_future(cycle.demarrage(self))
        asyncio.ensure_future(memory_feed.keeper())   # MÉMOIRE DU CORE : projets, GitHub, décisions, Plex, famille, conversations
        from ..brain import fil

        asyncio.ensure_future(fil.gardien())          # fil de conversation : résumé de la session d'avant, veille d'inactivité
        from ..brain import palace

        asyncio.ensure_future(palace.notes_keeper())  # notes Obsidian → palais en ~3 min, remplacées et pas empilées
        from jarvis_core.memoire import sauvegarde

        asyncio.ensure_future(sauvegarde.gardien())   # copie vérifiée de la mémoire, une fois par jour, hors du Core
        from . import awake

        asyncio.ensure_future(awake.run(self))   # pas de verrouillage au milieu d'un brief
        # « Jarvis bureau prêt » est écrit par le fil du micro, une fois le micro ouvert (voir _mic_thread), qui lance
        # ensuite les gestes : MediaPipe chargé en même temps qu'openWakeWord retardait le micro de 3 à 4 s (14/10).

    # ── annonces spontanées (veilleur proactif) ─────────────────────────
    def _busy(self) -> bool:
        return (self._thinking() or self._player is not None or self._capturing or self._dictate_next
                or self._pipecat_occupee())

    def _parle(self) -> bool:
        """Une voix de Jarvis est en route : le lecteur du Core, ou la voix à part (qui parle ou s'apprête à répondre)."""
        prise = self._voix_pipecat
        return self._player is not None or (prise is not None and prise.connectee and prise.etat_voix in ("thinking", "speaking"))

    def _pipecat_occupee(self) -> bool:
        """JARVIS_VOIX=pipecat : un tour de la voix Pipecat en cours, ou elle écoute, réfléchit, parle (sa prise)."""
        return self._voix_pipecat is not None and bool(self._voix_pipecat.occupee)

    @staticmethod
    def _quiet() -> dict[str, bool]:
        """Pendant un brief, ce que Jarvis dit n'est PAS écrit sous l'orbe : on a l'impression d'un script préparé."""
        return {"quiet": True} if _tour_on() else {}

    def _warm_cache_translations(self) -> None:
        """En mode Friday, les répliques du cache vocal sont traduites d'avance (arrière-plan) : aucune étape sans commentaire."""
        from jarvis_core.socle.langue.lang import english

        cache = getattr(self.orch, "voice_cache", None)
        if cache is None or not english():
            return
        from jarvis_core.socle.langue import i18n_core

        i18n_core.warm_async([str(e.get("text") or "") for pool in cache.by_event.values() for e in pool])

    def _set_call_mode(self, on: bool) -> None:
        """Appel WhatsApp : phase `call` de la machine — seulement « Hey Jarvis », ni suite ni coupure, et un délai
        maximal (JARVIS_CALL_MAX_S) : un appel jamais refermé ne laisse plus Jarvis sourd (défaut 17)."""
        now = time.monotonic()
        if on:
            try:
                max_s = float(os.environ.get("JARVIS_CALL_MAX_S") or ecoute.APPEL_MAX_S)
            except ValueError:
                max_s = ecoute.APPEL_MAX_S
            self._ecoute(ecoute.AppelDebut(now, max_s))
            self._cancel_nudge()
        else:
            self._ecoute(ecoute.AppelFin(now))
        logger.info("appel %s : %s", "en cours" if on else "terminé", "seul « Hey Jarvis » est écouté" if on else "écoute normale")
        self.bridge.emit({"t": "state", "state": "idle"})

    async def say_cached(self, event: str, bindings: dict[str, str] | None = None, *, repere: bool = False) -> bool:
        """Joue une réplique préenregistrée (cache vocal) — instantané, gratuit. Jamais par-dessus
        quelqu'un qui parle ou une autre phrase : dans ce cas, on la saute (règles de la banque : brain/voix.py).
        `repere` : l'accusé du réveil (« Oui ? »), joué pendant l'écoute, hors machine à états."""
        from ..brain import voix
        from jarvis_core.socle.langue.lang import english

        t_demande = voix.REGLES.demande()                # avant toute attente : une réplique trop en retard n'est plus dite
        cache = getattr(self.orch, "voice_cache", None)
        if cache is None:
            return False
        refus = voix.REGLES.refus(event, t_demande,
                                  voix_occupee=(self._capturing and not repere) or self._parle())
        if refus:
            logger.debug("réplique %s sautée : %s", event, refus)
            return False
        attente = voix.REGLES.attente_avant()
        if attente > 0:
            await asyncio.sleep(attente)
            if voix.REGLES.refus(event, t_demande, voix_occupee=(self._capturing and not repere) or self._parle()):
                return False
        if english():
            # Friday : le cache vocal est en français → la même réplique, traduite (traduction gardée), dite en direct en anglais.
            entry = cache.select(event, user_role="admin", bindings=bindings)
            if entry is None:
                return False
            from jarvis_core.socle.langue import i18n_core

            fr = str(entry.get("text") or "")
            en = i18n_core._load().get(fr.strip())
            if not en:
                i18n_core.warm_async([fr])                # traduite pour la prochaine fois ; cette fois, silence
                return False
            ev = await self.orch.speak(en)
            if ev.get("type") != "tts_audio":
                return False
            await self._play(ev, narration=self._thinking(), repere=repere)
            return True
        ev = cache.play(event, user_role="admin", bindings=bindings, eviter=voix.REGLES.a_eviter())
        if not ev:
            return False
        voix.REGLES.commence(ev)
        try:
            await self._play(ev, narration=self._thinking(), repere=repere)
        finally:
            voix.REGLES.finie()
        return True

    async def _prompt_when_free(self, text: str) -> None:
        """Consigne interne pour le cerveau (fin d'un travail long), sans couper une conversation en cours."""
        for _ in range(180):
            if not self._busy():
                break
            await asyncio.sleep(1)
        self._start_turn(text, silent=True)

    async def _say_now(self, text: str) -> None:
        """Une courte phrase dite tout de suite (pendant un outil), sans attendre la fin du tour."""
        if self._capturing:
            return
        from jarvis_core.socle.langue.lang import english, looks_french

        if english() and looks_french(text):          # Friday ne parle jamais français : mieux vaut se taire
            logger.info("phrase française tue en mode anglais : « %s »", text[:60])
            return
        self.bridge.emit({"t": "text", "role": "jarvis", "text": text, **self._quiet()})
        if self._voix_pipecat is not None:              # JARVIS_VOIX=pipecat : c'est la voix à part qui le dit, à son tour
            self._derniere_parole = asyncio.ensure_future(self._a_son_tour(text, attendre_conversation=False))
            return
        ev = await self.orch.speak(text)
        if ev.get("type") == "tts_audio":
            await self._play(ev, narration=self._thinking())   # en plein travail : pas de fenêtre de suite

    def _deja_annonce(self, text: str) -> bool:
        """La même annonce déjà faite il y a moins de 2 minutes (deux automatisations qui signalent la même chose) : une fois suffit."""
        t, vues = time.monotonic(), self.__dict__.setdefault("_annonces", {})
        for k in [k for k, quand in vues.items() if t - quand > 120]:
            del vues[k]
        cle = " ".join(text.lower().split())
        deja = cle in vues
        vues[cle] = t
        return deja

    async def _a_son_tour(self, texte: str, *, attendre_conversation: bool) -> bool:
        """Une annonce ou une phrase d'outil, dans la MÊME file que les réponses (`_play_lock`) : jamais au milieu d'une autre (22/12).
        Avant, elle partait droit à la voix et se glissait entre deux phrases d'une réponse. False : la voix n'était pas là."""
        prise, gen = self._voix_pipecat, self._speech_gen
        async with self._play_lock:
            for _ in range(1200 if attendre_conversation else 200):
                if gen != self._speech_gen:
                    return True                          # « stop » entre-temps : on se tait, sans notification
                if not (prise.occupee if attendre_conversation else prise.etat_voix == "speaking"):
                    break
                await asyncio.sleep(0.1)
            else:
                return False
            if not prise.connectee:
                return False
            self._recent_said.append((time.monotonic(), texte))
            await prise.dire_jusqu_au_bout(texte)
            return True

    async def announce(self, text: str, force: bool = False) -> None:
        """Parle de lui-même — jamais par-dessus une conversation."""
        from jarvis_core.socle.langue.lang import english, looks_french

        if english() and looks_french(text):
            logger.info("annonce française tue en mode anglais : « %s »", text[:60])
            return
        for _ in range(120):  # jusqu'à 2 min pour trouver un blanc
            if not self._busy():
                break
            await asyncio.sleep(1)
        else:
            await self._notify(text)
            return
        proc = await asyncio.create_subprocess_exec(
            "qs", "-p", "/usr/share/omarchy/shell", "ipc", "call", "notifications", "isDnd",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        dnd, _ = await proc.communicate()
        if dnd.decode().strip() == "on" and not force:  # mode film / ne pas déranger : en silence (sauf rappel demandé)
            await self._notify(text)
            return
        if self._deja_annonce(text):
            logger.info("annonce répétée, pas redite · « %s »", text[:100])
            return
        logger.info("annonce · « %s »", text[:100])
        self.bridge.cible, self._origine = "", "annonce"   # une annonce de lui-même : au PC (écran et voix)
        self.bridge.emit({"t": "text", "role": "jarvis", "text": text, **self._quiet()})
        if self._voix_pipecat is not None:
            # JARVIS_VOIX=pipecat : l'annonce part vers la voix à part (paquet « annonce »), qui la dit et rouvre sa
            # fenêtre de suite ; voix absente (service arrêté) : notification, comme une synthèse ratée.
            if not await self._a_son_tour(text, attendre_conversation=True):
                await self._notify(text)
            return
        ev = await self.orch.speak(text)
        if ev.get("type") == "tts_audio":
            await self._play(ev)  # sa fin ouvre la fenêtre de suite : on peut répondre
        else:
            await self._notify(text)

    # ── commandes venant de l'orbe ──────────────────────────────────────
    async def _brancher_voix_pipecat(self) -> None:
        """JARVIS_VOIX=pipecat : le micro et la voix sont au service jarvis-voix-pipecat ; le Core lui sert de cerveau par
        sa prise (origine VOIX), et garde l'orbe, l'interface, les gestes et tout le reste."""
        from ..boucle.pipecat import prise

        self._voix_pipecat = prise.PriseVoix(prise.cerveau_du_bureau(self.orch, self._declare_speaker), ecran=self.bridge)
        self._voix_pipecat.apres_voix = self._reponse_dite
        from ..brain import ai_dialogue

        if ai_dialogue.reprendre():
            logger.info("dialogue IA · repris avec %s après le redémarrage", ai_dialogue.partner())
        await self._voix_pipecat.demarrer()
        self.bridge.emit({"t": "mic", "ok": True})
        self._lancer_gestes()
        logger.info("Jarvis bureau prêt · voix Pipecat (service à part)")

    async def _au_pc(self, flux: Any) -> None:
        """Des messages qui arrivent au fil de l'eau, montrés à l'écran du PC sans détourner un tour de la tablette."""
        from jarvis_core.socle.util import ui_hook as _uh

        async for genre, donnees in flux:
            avant, self.bridge.cible = self.bridge.cible, ""
            try:
                _uh.show(genre, **donnees)
            finally:
                self.bridge.cible = avant

    async def on_command(self, cmd: str) -> None:
        if self._voix_pipecat is not None and await self._voix_pipecat.commande_orbe(cmd):
            return
        verb, _, arg = cmd.partition(" ")
        if verb == "listen":
            await self._activer("ptt")            # la machine décide : 2e clic pendant l'écoute = annulé (défaut 21)
        elif verb == "pw":                       # mot de passe saisi dans l'interface : jamais journalisé
            from ..socle.securite import pwgate

            pwgate.submit(arg)
        elif verb == "orb":
            # Clic sur l'orbe : s'il parle, réfléchit, écoute ou si le brief tourne → STOP net (et brief en pause) ;
            # sinon, brief en pause → reprise.
            from jarvis_core.modules.corps.soi import presentation

            if self._player is not None or self._thinking() or self._capturing or presentation.tour_running():
                self._ecoute(ecoute.Annuler(time.monotonic()))
                self._cancel_listen.set()
                if self._turn is not None and not self._turn.done():
                    self._turn.cancel()
                await self.stop_speaking()
                if self.orch.voice is not None:
                    self.orch.voice.cancel()
                from ..brain import agent_brain_enabled

                if agent_brain_enabled():
                    from jarvis_core.socle.moteur.moteur import choisir_moteur

                    await choisir_moteur().interrompre()
                presentation.tour_pause()
                self.bridge.state("idle")
                logger.info("orbe cliquée : stop (brief en pause)")
            elif presentation._tour["active"] and presentation._tour["paused"]:
                logger.info("orbe cliquée : reprise du brief")
                self._start_turn("reprends")
        elif verb == "tvretry" and arg.strip():   # bouton « Réessayer » de la fenêtre de vérification télé (TvPip)
            from jarvis_core.modules.maison.cinema import tv_verif

            async def _relancer(vid: str) -> None:
                res = await tv_verif.reessayer(vid)
                await self.announce(res.replace("NON CONFIRMÉ : ", "").split(" Dis-le")[0][:240], force=True)

            asyncio.ensure_future(_relancer(arg.strip()))
        elif verb == "arret":                    # jarvis-avant-arret (ExecStop) : sauvegarder, annoncer, montrer
            from . import cycle

            asyncio.ensure_future(cycle.avant_arret(self, arg.strip()))
        elif verb == "stop":
            self._speech_gen += 1                 # les morceaux de réponse en attente ne joueront plus
            self._ecoute(ecoute.Annuler(time.monotonic()))
            self._cancel_listen.set()
            if self._turn is not None and not self._turn.done():
                self._turn.cancel()           # sinon la réponse interrompue est quand même dite
            await self.stop_speaking()
            if self.orch.voice is not None:
                self.orch.voice.cancel()
            from ..brain import agent_brain_enabled

            if agent_brain_enabled():
                from jarvis_core.socle.moteur.moteur import choisir_moteur

                await choisir_moteur().interrompre()
            self.bridge.state("idle")
        elif verb == "media":
            # Vidéo en lecture dans l'interface : pas d'écoute de suite (le son de la
            # vidéo serait pris pour une demande), seulement « Hey Jarvis ».
            self._ecoute(ecoute.Media(arg.strip() == "on", time.monotonic()))
            if self._media_playing:
                self._cancel_nudge()
        elif verb == "prompt" and arg.strip():
            await self.stop_speaking()
            self._start_turn(arg.strip(), silent=True)
        elif verb == "announce" and arg.strip():
            # Rappel, alerte : Jarvis le dit lui-même par l'orbe (sans interface ni réflexion), sans couper personne.
            asyncio.ensure_future(self.announce(arg.strip(), force=True))   # un rappel demandé : même en « ne pas déranger »
        elif verb == "say" and arg.strip():
            from ..socle.securite import project_policy

            project_policy.heard(arg.strip())     # tapé par la personne : vaut parole (accord de déploiement)
            from jarvis_core.modules.famille.ecole import revisions

            revisions.noter_clic(arg.strip())         # un clic de quiz : noté pour l'enfant qui révise (hors dépôt)
            await self.stop_speaking()
            # Même chrono de latence que la voix, parti de l'envoi (13/10, mesure de l'étape 1 du §5.10).
            self._t_said = self._t_heard = time.monotonic()
            self._origine = "clavier"
            canaux.entrer(canaux.adaptateurs.clavier())      # garde unique (6B), chaîne des canaux (8c) : LOCAL à l'entrée
            self.bridge.cible = ""
            self._start_turn(arg.strip())
        elif verb == "ui" and arg.strip() in ("open", "close", "toggle", "parametres"):
            # Commande pour l'interface (raccourci clavier, mot) : ouvrir / fermer.
            self.bridge.emit({"t": "ui_cmd", "cmd": arg.strip()})
        elif verb == "ui":
            # L'interface plein écran s'affiche / se cache : l'orbe flottante suit.
            from jarvis_core.socle.util import ui_hook as _uh

            _uh.interface_visible = arg.strip() == "on"
            self.bridge.emit({"t": "ui", "visible": arg.strip() == "on"})
        elif verb == "uistate" and arg.strip():   # état réel de l'interface (fenêtres affichées), envoyé par la page
            from jarvis_core.socle.util import ui_hook as _uh

            try:
                parties = _uh.maj_etat(json.loads(arg))
            except ValueError:
                parties = []
            for f in parties:
                logger.info("interface · fenêtre disparue : %s « %s » (affichée %s s)", f.get("type"), str(f.get("titre"))[:40], f.get("age_s"))
        elif verb == "graphe":                   # la vue graphe du PC : son état, une carte déplacée ou ouverte
            if arg.split(" ")[0] == "controle":  # le check système : la roue de cette vue, au fil de l'eau
                from jarvis_core.modules.corps.soi import controle

                asyncio.ensure_future(self._au_pc(controle.flux(arg.partition(" ")[2])))
                return
            if arg.split(" ")[0] == "monde":     # la constellation : ce qu'une source contient (lecture seule)
                from jarvis_core.modules.corps.interface import mondes

                asyncio.ensure_future(self._au_pc(mondes.flux(arg.partition(" ")[2])))
                return
            from jarvis_core.modules.memoire.graphe import graphe_tools

            from jarvis_core.socle.util import ui_hook as _uh

            messages = await graphe_tools.commande(arg)
            avant, self.bridge.cible = self.bridge.cible, ""   # au PC, sans détourner un tour de la tablette
            try:
                for genre, donnees in messages:
                    _uh.show(genre, **donnees)
            finally:
                self.bridge.cible = avant
        elif verb == "veille":                  # la vue Veille du PC : son état, ou une menace marquée traitée
            from jarvis_core.modules.monde.veille import veille_tools

            from jarvis_core.socle.util import ui_hook as _uh

            messages = await veille_tools.commande(arg)
            avant, self.bridge.cible = self.bridge.cible, ""
            try:
                for genre, donnees in messages:
                    _uh.show(genre, **donnees)
            finally:
                self.bridge.cible = avant
        elif verb in ("mute", "unmute"):
            self.wake_enabled = verb == "unmute"
            self.bridge.emit({"t": "wake", "on": self.wake_enabled})
            asyncio.ensure_future(self.say_cached("mic_on" if self.wake_enabled else "mic_off"))   # « Microphone activé / désactivé. »

    # ── gestes de la main (caméra) ──────────────────────────────────────
    _GESTURE_LABEL = {"Victory": "✌️", "Open_Palm": "✋", "Closed_Fist": "✊", "Thumb_Up": "👍", "Pointing_Up": "☝️"}
    _SENSITIVE = re.compile(r"envoi|envoie|déplo|deplo|confirm|valid|pai|achet|supprim|terminal|mot de passe|commande", re.I)

    async def on_object(self, name: str) -> None:
        """Mode caméra en direct : un nouvel objet tenu devant l'objectif → Jarvis le nomme."""

        if getattr(self, "_obj_busy", False):
            return                                   # une analyse est déjà en cours
        self._obj_busy = True
        try:
            await self._analyse_object(name)
        finally:
            self._obj_busy = False

    async def _analyse_object(self, name: str) -> None:
        from jarvis_core.socle.util import ui_hook
        from . import gestures_cam

        ui_hook.show("camera_live", objets=list(gestures_cam.live_seen), analyse=name, analyse_t=time.time())
        for _ in range(40):                          # Jarvis finit sa phrase, puis regarde l'objet
            if not (self._capturing or self._player is not None or self._thinking()):
                break
            await asyncio.sleep(0.5)
        else:
            return
        if not gestures_cam.LIVE.is_set():
            return
        # Jarvis regarde vraiment l'objet (gros plan) et le décrit ; la réponse s'affiche à droite.
        self._last_reply = ""
        self._start_turn(
            f"[Consigne interne — caméra en direct, ne la lis pas. On vient de te montrer un objet ("
            + ("le détecteur ne le connaît pas : il est dans la main" if name == "objet tenu" else f"le détecteur dit : {name}")
            + f"). Appelle object_focus pour le regarder de près, puis dis ce que c'est en une ou deux phrases "
            f"naturelles, avec un détail précis (couleur, marque, matière, usage) ; corrige le détecteur s'il se trompe. "
            f"Commence par le nom de l'objet. Pas de question.]", silent=True)
        turn = self._turn
        try:
            await turn
        except Exception:  # noqa: BLE001
            pass
        reply = (self._last_reply or "").strip()
        named = re.split(r"[,.:;!—–(]", reply, maxsplit=1)[0].strip()[:40] if reply else name
        named = re.sub(r"^(c'est |voici |ça, c'est |je vois )", "", named, flags=re.I) or name
        if gestures_cam.live_seen and gestures_cam.live_seen[-1] == name:
            gestures_cam.live_seen[-1] = named        # le nom donné par Jarvis, plus juste que le détecteur
        if gestures_cam.LIVE.is_set():
            ui_hook.show("camera_live", objets=list(gestures_cam.live_seen),
                         detail={"nom": named, "texte": reply, "shot": gestures_cam.focus.get("shot", "")})

    async def on_gesture(self, name: str) -> None:
        from jarvis_core.modules.corps.soi import presentation

        logger.info("geste %s → capture=%s parle=%s réfléchit=%s brief=%s suite=%s réveil=%s", name, self._capturing,
                    self._player is not None, self._thinking(), _tour_on(), self._in_followup(), self.wake_enabled)

        def show(what: str) -> None:
            self.bridge.emit({"t": "text", "role": "user", "text": f"{self._GESTURE_LABEL.get(name, '')} {what}", "who": ""})

        if time.monotonic() < getattr(self, "_wave_until", 0.0) and name in ("Open_Palm", "Victory", "Closed_Fist", "Thumb_Up"):
            self._wave_until = 0.0                # le signe de la main attendu : on ne met PAS en pause, on continue
            logger.info("signe de la main reçu (%s) : le brief continue", name)
            self._start_turn("[Consigne interne du brief — ne la lis pas] %OWNER% vient de te répondre d'un signe de la main. Réponds par "
                             "UNE phrase brève et complice, puis dis-lui : « À tout à l'heure %OWNER%, laisse-moi finir ce brief et "
                             "on parlera de mon argent. » Rien d'autre.".replace("%OWNER%", __import__("jarvis_core.socle.config.foyer", fromlist=["x"]).fill("%OWNER%")),
                             silent=True)
            return
        if name == "Pointing_Up":                   # ☝️ : ouvre / ferme l'interface plein écran
            show("geste : interface")
            self.bridge.emit({"t": "ui_cmd", "cmd": "toggle"})
            return
        busy = self._player is not None or self._thinking() or _tour_on() or self._media_playing
        if name == "Open_Palm" and (self._player is not None or _tour_on() or self._media_playing):
            show("geste : pause")                   # ✋ : tout ce qui joue se met en PAUSE (✊ reprend là où c'était)
            await self._gesture_pause()
            return
        if name == "Closed_Fist" and getattr(self, "_gesture_paused", None):
            show("geste : on reprend")
            await self._gesture_resume()
            return
        if name == "Open_Palm" and not busy:
            name = "Victory"                        # main ouverte au repos = on fait signe : Jarvis se réveille
        if name == "Victory":                       # réveil, comme « Hey Jarvis »
            if not self.wake_enabled or self._capturing:
                return
            show("geste : je vous écoute")
            self.bridge.emit({"t": "woke"})
            await self._activer("geste")
        elif name == "Open_Palm":                   # stop / pause (il parle, réfléchit, brief ou vidéo)
            show("geste : stop")
            self._speech_gen += 1
            await self.stop_speaking()
            if _tour_on() or self._media_playing:
                self._start_turn("pause")
        elif name == "Closed_Fist":                 # reprise du brief
            if presentation._tour["active"] and presentation._tour["paused"]:
                show("geste : on reprend")
                self._start_turn("reprends")
        elif name == "Thumb_Up":                    # « oui » à une question simple
            if not self._in_followup() or self._capturing or self._thinking():
                return
            if self._SENSITIVE.search(self._last_reply or ""):
                show("geste : pour ça, dites « oui » à voix haute")
                return
            show("geste : oui")
            self._start_turn("oui (d'un pouce levé — pas une confirmation d'action sensible)")

    # ── le téléphone (telephone.py) ─────────────────────────────────────
    async def tour_telephone(self, texte: str) -> str:
        """Un message tapé par le propriétaire sur son téléphone (appareil identifié par Tailscale). Même cerveau, même
        mémoire ; la réponse revient en texte, rien n'est dit ni affiché à la maison. Vaut une phrase tapée (un « oui »
        y vaut accord, owner_gate) mais compte comme un geste distant : aucune action critique (critique.py)."""
        from jarvis_core.modules.satellites.android import telephone
        from ..socle.securite import project_policy

        if (self._telephone is not None or self._thinking() or self._capturing or self._player is not None
                or self._pipecat_occupee()):
            return "Je suis occupé à la maison en ce moment. Réessaie dans une minute."
        project_policy.heard(texte)
        canaux.entrer(canaux.adaptateurs.telephone(texte))   # chaîne des canaux (8c) : APPAREIL, distance signalée
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._telephone = fut
        self.orch._texte_seul = True
        self._origine = "telephone"
        self._last_reply = ""
        self._t_said = self._t_heard = time.monotonic()
        from jarvis_core.modules.communication.messages import ntfy_tools

        # Un « oui » touché sous une notification répond à CETTE notification, que le cerveau n'a pas forcément écrite
        # (rapport, alerte, mission) : il la reçoit en contexte.
        notifs = "".join(f" — {time.strftime('%H:%M', time.localtime(t))} « {ti} » : {m}"
                         for t, ti, m in ntfy_tools.recents())
        self._start_turn(texte, silent=True, hint=(
            "[Message TAPÉ par le propriétaire sur son téléphone, hors de la maison, par le réseau privé. Ta réponse "
            "lui revient par écrit sur le téléphone : rien n'est dit ni affiché à la maison, donc ne parle pas "
            "d'écran ni de fenêtre ; réponds en texte, clairement, sans markdown lourd. Action critique (porte, "
            "alarme, réseau, alimentation…) : impossible à distance, dis-le."
            + (f" Notifications envoyées à son téléphone dans l'heure (il répond peut-être à la dernière) :{notifs}"
               if notifs else "") + "]"))
        try:
            return await asyncio.wait_for(asyncio.shield(fut), telephone.ATTENTE_S)
        except asyncio.TimeoutError:
            fut.add_done_callback(self._reponse_tardive)
            return "Je travaille encore dessus. Je t'envoie la réponse par notification dès qu'elle est prête."

    # ── la tablette murale (tablette.py) ──────────────────────────────────
    async def tour_tablette(self, texte: str, device_id: str) -> None:
        """Une phrase dite ou tapée à la tablette murale : un tour ORDINAIRE de Jarvis (même cerveau, mêmes outils,
        mêmes fenêtres que le bureau), dont la voix sort sur la tablette. Compte comme un geste distant : aucune action
        critique, et ne vaut jamais accord (owner_gate n'écoute que le bureau)."""
        if self._telephone is not None:
            return
        await self.stop_speaking()
        canaux.entrer(canaux.adaptateurs.tablette(texte))    # chaîne des canaux (8c) : APPAREIL, distance signalée
        self._sortie_tablette = device_id
        self._origine = "tablette"
        self.bridge.cible = device_id                # ses fenêtres et son chat vont à CETTE tablette, pas au PC
        self._t_said = self._t_heard = time.monotonic()
        self.bridge.emit({"t": "text", "role": "user", "text": texte})
        from jarvis_core.modules.satellites.android import tablette

        nom = next((a.get("nom") for a in tablette.appareils() if a.get("id") == device_id), "") or device_id
        self._start_turn(texte, hint=(
            f"[Demande faite DEPUIS la tablette « {nom} » ({device_id}), pas depuis le PC : ta voix sort sur cette "
            "tablette et tes fenêtres s'y affichent. « Ouvre/lance <appli> » vise une application DE CETTE TABLETTE : "
            "outil tablette (action ouvrir ; action applis pour la liste) ; « lance <film ou série> » l'ouvre dans l'appli Plex "
            "de CETTE tablette (outil tablette, action plex), pas sur la télé.]"))

    async def _jouer_sur_tablette(self, ev: dict[str, Any]) -> bool:
        """La voix d'un tour de la tablette part sur son haut-parleur (WAV entier) ; on attend qu'elle ait fini."""
        from jarvis_core.modules.satellites.android import tablette

        dev = getattr(self, "_sortie_tablette", None)
        if self._origine != "tablette" or not tablette.connectee(dev):
            return False
        payload = dict(ev)
        if payload.get("flux") and not payload.get("audio_b64"):
            from ..connexions.elevenlabs.client import ElevenLabsLive

            f = payload["flux"]
            live = ElevenLabsLive()
            live.model_id = f.get("modele") or live.model_id
            wav = await live.synthesize(f["texte"], voice_id=f["voix"])
            payload["audio_b64"] = base64.b64encode(wav).decode("ascii")
        if not payload.get("audio_b64"):
            return False
        self.bridge.state("speaking")
        await tablette.envoyer_voix(str(dev), payload)
        await tablette.attendre_lecture(str(dev), 8.0 + len(base64.b64decode(payload["audio_b64"])) / 32000.0)
        self.bridge.state("idle")
        return True

    def _fin_telephone(self, reponse: str, *, terminer: bool = True) -> None:
        """La réponse est rendue au téléphone (une seule fois). `terminer` : le tour est fini, la maison retrouve sa
        voix. La réponse arrive AVANT la synthèse vocale du Core : la rendre ne doit pas encore rendre la voix."""
        fut = self._telephone
        if fut is None:
            return
        if not fut.done():
            fut.set_result((reponse or "").strip() or "C'est fait.")
        if terminer:
            self._telephone = None
            self.orch._texte_seul = False

    @staticmethod
    def _reponse_tardive(fut: asyncio.Future) -> None:
        """La réponse est arrivée après que la page du téléphone a cessé d'attendre : elle part par ntfy."""
        if fut.cancelled() or fut.exception() is not None:
            return
        from jarvis_core.modules.satellites.android import telephone
        from jarvis_core.modules.communication.messages import ntfy_tools

        asyncio.ensure_future(asyncio.to_thread(
            ntfy_tools.envoyer, "Jarvis", str(fut.result()), lien=telephone.lien_page()))

    def _start_turn(self, text: str, silent: bool = False, hint: str = "") -> None:
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        self._close_followup()
        self._cancel_nudge()
        if self._telephone is None:
            self._ecoute(ecoute.TourDebut(time.monotonic()))   # une écoute en cours s'efface : la demande part d'ailleurs
        if not silent:
            self._nudges = 0          # l'enfant a répondu : on repart de zéro
            from jarvis_core.modules.corps.soi import presentation

            presentation.tour_pause()        # on lui parle pendant le brief : il s'arrête pour répondre
            coupe = self._consigne_coupure()
            if coupe:
                hint = f"{hint} {coupe}".strip()
        self._tour_interne = silent
        self._turn = asyncio.ensure_future(self._chat(text, silent, hint))

    # ── ce qui a été entendu avant une coupure (doc Voice : conversation.item.truncate) ─────────────────────
    def _noter_coupure(self) -> None:
        """Au moment où sa voix est coupée : la partie de la phrase réellement entendue, pour le prochain tour."""
        texte = (self._speaking_text or "").strip()
        if not texte or (self._player is None and not self._player_paused):
            return                                   # il ne parlait pas : rien à dire au cerveau
        env = self._play_env
        duree = len(env) / 30.0 if env else None
        entendu = texte_entendu(texte, float(self._play_pos), duree)
        if entendu == texte:
            self._coupure_hint = ""                  # coupé à la toute fin : tout a été entendu
            return
        if entendu:
            self._coupure_hint = (f"[Consigne interne : tu as été coupé par la voix. Entendu seulement : « {entendu} ». "
                                  "Le reste n'a pas été dit : ne le répète pas sauf si on te le demande, "
                                  "réponds à ce qui suit.]")
        else:
            self._coupure_hint = ("[Consigne interne : tu as été coupé par la voix avant d'avoir pu parler : "
                                  "rien de ta réponse n'a été entendu. Réponds à ce qui suit.]")
        self._coupure_hint_t = time.monotonic()
        logger.info("coupure · entendu « %s »", entendu[:60] if entendu else "(rien)")

    def _consigne_coupure(self) -> str:
        """La consigne de coupure, une seule fois, et seulement dans les deux minutes qui suivent."""
        hint, self._coupure_hint = self._coupure_hint, ""
        if not hint or time.monotonic() - self._coupure_hint_t > 120.0:
            return ""
        return hint

    def _coupure_acoustique(self) -> bool:
        """La détection de parole suffit à couper pour de bon (doc Voice `server_vad`, Cindy) : une fois sa voix en
        pause, ce que vérifie `VerifCoupure` n'est plus son écho, avec ou sans annulation d'écho (2/11 ; avant : il
        fallait l'annulation d'écho). Sauf pendant un brief : une conversation de pièce y est attendue, la coupure
        reste provisoire et la transcription tranche."""
        return not _tour_on()

    # ── brief : visite guidée qui s'enchaîne d'elle-même ─────────────────
    def _arm_tour(self) -> None:
        from jarvis_core.modules.corps.soi import presentation
        from jarvis_core.modules.famille.personas import recette_tools

        if recette_tools.en_cours() and self.loop is not None and not self._media_playing:
            self.loop.call_later(1.2, self._recette_step)      # Gaston a fini de commenter : la phase suivante

        from jarvis_core.modules.famille.personas import seance_tools

        if seance_tools.en_cours() and self.loop is not None and not self._media_playing:
            delai = seance_tools.armer()                       # Victoria a fini de commenter : le minuteur de l'étape part
            if delai is not None:
                self.loop.call_later(max(1.2, delai + 0.3), self._seance_step)

        if presentation.tour_running() and self.loop is not None and not self._media_playing:
            presentation.step_finished()                 # le tour de l'étape est terminé : elle est faite
            if presentation._tour.pop("wave_pending", False):
                self._wave_until = time.monotonic() + 25.0    # étape caméra : la suite attend son signe de la main (25 s au plus)
            self._armer_etape(self._pause_etape())

    @staticmethod
    def _pause_etape() -> float:
        """Attente avant l'étape suivante (21/11). Avant : 2 s après la voix, quelle que soit la scène — les fenêtres prévues
        à 26 s ou 50 s n'apparaissaient jamais, tout défilait sans qu'on comprenne. Maintenant : au moins PAUSE_ETAPE_S, et
        jusqu'à ce que la dernière fenêtre de la scène soit apparue (délai envoyé par la page) plus LECTURE_S pour la lire."""
        from jarvis_core.socle.util import ui_hook as _uh

        e = _uh.etat_interface or {}
        try:
            reste = float(e.get("revelation_s") or 0) - (time.time() - float(e.get("recu") or time.time()))
        except (TypeError, ValueError):
            reste = 0.0
        pause = PAUSE_ETAPE_S if reste <= 0 else reste + LECTURE_S
        pause = min(max(PAUSE_ETAPE_S, pause), 60.0)
        logger.info("brief · étape suivante dans %.0f s (fenêtres encore à venir : %.0f s)", pause, max(0.0, reste))
        return pause

    def _tour_rescue(self) -> None:
        """Une capture s'est terminée sans demande (silence, bruit, conversation de la pièce) alors que le brief tournait :
        le réveil avait coupé l'étape en cours et plus rien ne la relançait (« brief muet »). On rejoue l'étape coupée,
        ou on enchaîne si elle était finie. JARVIS_BRIEF_FIXES=0 : ancien comportement."""
        from jarvis_core.modules.corps.soi import presentation

        if not BRIEF_FIXES or self.loop is None or not presentation.tour_running():
            return
        if self._thinking() or self._parle() or self._capturing or self._media_playing:
            return                                    # il parle ou réfléchit déjà : la boucle normale reprendra
        logger.info("brief · réveil sans demande : l'étape reprend")
        presentation.tour_pause()
        presentation.tour_resume()                           # rejoue l'étape si elle avait été coupée en plein milieu
        self._armer_etape(1.5)

    def _armer_etape(self, delai: float) -> None:
        """Une seule étape en attente à la fois : une question posée entre deux chapitres n'en fait pas partir deux."""
        if (h := self.__dict__.get("_etape_h")) is not None:
            h.cancel()
        self._etape_h = self.loop.call_later(delai, self._tour_step)

    def _tour_step(self) -> None:
        from jarvis_core.modules.corps.soi import presentation

        if not presentation.tour_running():
            return
        if time.monotonic() < getattr(self, "_wave_until", 0.0):
            if self.loop is not None:
                self.loop.call_later(1.0, self._tour_step)    # on attend le signe de la main
            return
        if self._capturing or self._thinking() or self._parle():
            # occupé (il écoute encore après « reprends », il finit une phrase) : on réessaie, une seule relance à la fois
            if self.loop is not None and not getattr(self, "_tour_retry", False):
                self._tour_retry = True

                def again() -> None:
                    self._tour_retry = False
                    self._tour_step()
                self.loop.call_later(1.5, again)
            return
        step = presentation.tour_next()
        if step:
            intro, prompt = step
            logger.info("brief · étape suivante · « %s »", intro)
            self._start_turn(prompt, silent=True)
            # La transition est dite tout de suite : elle meuble pendant que l'outil
            # prépare les fenêtres (la vraie réponse la coupe si elle arrive avant).
            asyncio.ensure_future(self._narrate(intro))

    def _recette_step(self) -> None:
        """Recette de Gaston : la phase suivante s'affiche et part au cerveau (même mécanique que le brief)."""
        from jarvis_core.modules.famille.personas import recette_tools

        if not recette_tools.en_cours():
            return
        if self._capturing or self._thinking() or self._parle():
            if self.loop is not None and not getattr(self, "_recette_retry", False):
                self._recette_retry = True

                def again() -> None:
                    self._recette_retry = False
                    self._recette_step()
                self.loop.call_later(1.5, again)
            return
        prompt = recette_tools.prochaine()
        if prompt:
            logger.info("recette · phase suivante")
            self._start_turn(prompt, silent=True)

    def _seance_step(self) -> None:
        """Séance de Victoria : le minuteur de l'étape est écoulé, l'étape suivante s'affiche et part au cerveau."""
        from jarvis_core.modules.famille.personas import seance_tools

        if not seance_tools.en_cours():
            return
        reste = seance_tools.reste()
        if reste is not None and reste > 0.25:          # relancé trop tôt (pause puis reprise) : on attend la fin
            if self.loop is not None:
                self.loop.call_later(reste + 0.3, self._seance_step)
            return
        if self._capturing or self._thinking() or self._parle():
            if self.loop is not None and not getattr(self, "_seance_retry", False):
                self._seance_retry = True

                def again() -> None:
                    self._seance_retry = False
                    self._seance_step()
                self.loop.call_later(1.5, again)
            return
        prompt = seance_tools.prochaine()
        if prompt:
            logger.info("séance · étape suivante")
            self._start_turn(prompt, silent=True)

    # ── relance (personnage pédagogue) : silence de l'enfant → reformuler ──
    def _cancel_nudge(self) -> None:
        h = getattr(self, "_nudge_h", None)
        if h is not None:
            h.cancel()
        self._nudge_h = None

    def _arm_nudge(self) -> None:
        from jarvis_core.modules.famille.personas import personas

        act = personas.active_persona()
        wait = (act[1].get("nudge_s") if act else None)
        if not wait or not self._last_reply.rstrip().endswith("?") or getattr(self, "_nudges", 0) >= 2 or self.loop is None:
            return
        self._cancel_nudge()
        self._nudge_h = self.loop.call_later(float(wait), self._nudge)

    def _nudge(self) -> None:
        self._nudge_h = None
        if self._capturing or self._thinking() or self._parle() or self._media_playing:
            return
        self._nudges = getattr(self, "_nudges", 0) + 1
        logger.info("relance n°%d (pas de réponse)", self._nudges)
        self._start_turn(
            "[Consigne interne, pas une phrase de l'enfant : elle n'a rien répondu depuis un moment. "
            "Reformule ta dernière question autrement, plus simplement, avec un exemple concret ou un indice "
            "(ou deux choix possibles), gentiment, et rappelle qu'elle peut aussi cliquer sur l'écran. Une ou deux phrases.]",
            silent=True)

    async def _chat(self, text: str, silent: bool = False, hint: str = "") -> None:
        if not silent:
            from jarvis_core.modules.famille.personas import personas
            from . import journal

            sp = personas.active_speaker()
            self.bridge.emit({"t": "text", "role": "user", "text": text, "who": sp["name"] if sp else ""})
            journal.log("user", text)
        if self._telephone is None:
            self.bridge.state("thinking")
        # Ordre simple reconnu : exécuté tout de suite, sans l'IA.
        from .fastpath import try_fast

        from . import fastpath

        fastpath.on_tool = lambda name, args: self._on_tool(name, args)
        fastpath.on_result = lambda name, text: self.bridge.emit({"t": "result", "name": name, "text": text[:2500]})
        from ..brain import ai_dialogue

        said = None if ai_dialogue.active() else await try_fast(text)      # une autre IA ne déclenche aucun raccourci
        if said and self._telephone is not None:   # téléphone : l'ordre est fait, la réplique part en texte
            if said.startswith("§"):
                said = {"mission_dev_music_stop": "Je coupe la musique.",
                        "mission_dev_music_resume": "Je relance la musique."}.get(said[1:], "C'est fait.")
            from . import journal

            journal.log("jarvis", said)
            self._fin_telephone(said)
            return
        if said and said.startswith("§"):          # réponse = réplique préenregistrée du pack vocal
            event = said[1:]
            self._t_heard = 0.0
            if await self.say_cached(event):
                self._last_reply = event
                self.bridge.state("idle")
                return
            said = {"mission_dev_music_stop": "Je coupe la musique.", "mission_dev_music_resume": "Je relance la musique."}.get(event, "C'est fait.")
        if said:
            self._last_reply, self._t_heard = said, 0.0
            self.bridge.emit({"t": "text", "role": "jarvis", "text": said, **self._quiet()})
            from . import journal

            journal.log("jarvis", said)
            ev = await self.orch.speak(said)
            if ev.get("type") == "tts_audio":
                await self._play(ev)
            else:
                self.bridge.state("idle")
            return
        self._turn_t0 = time.monotonic()
        self._last_narr = 0.0
        self._narr_said = set()
        from ..boucle import attente as repliques

        self._situation = repliques.situation(text)
        self._outils_tour, self._lents_en_cours = [], set()
        watchdog = asyncio.ensure_future(self._still_working(silent))
        from ..boucle import parole_anticipee as phrases

        parole = self._parole_anticipee(silent)
        phrases.poser(parole)
        try:
            await self.orch.handle_user_chat(self.sink, f"{hint} {text}" if hint else text)
        except asyncio.CancelledError:
            if parole is not None:
                parole.arreter()
            self._fin_telephone("Interrompu : quelqu'un vient de parler à Jarvis à la maison. Réessaie dans un instant.")
            raise
        except Exception:  # noqa: BLE001
            logger.exception("tour de parole")
            if self._telephone is not None:
                self._fin_telephone("Une erreur est survenue de mon côté. Réessaie, ou regarde le journal du Core.")
            else:
                self.bridge.state("idle")
                await self.say_cached("error_generic")      # « Une erreur est survenue. » plutôt qu'un silence
        finally:
            watchdog.cancel()
            if parole is not None:
                parole.arreter()
            phrases.retirer(parole)
            self._turn_t0 = 0.0
            self._protected.clear()
            if self._telephone is None:
                self._ecoute(ecoute.TourFin(time.monotonic()))   # tour fini sans voix : repos (sa voix, elle, a sa fin)
            self._fin_telephone(self._last_reply if self._telephone is not None else "")

    def _parole_anticipee(self, silent: bool) -> Any:
        """La parole anticipée de ce tour (boucle/parole_anticipee.py), ou None : seulement pour la voix du PC, en français, sans
        persona ni dialogue avec une autre IA ; la tablette, le Pi et le téléphone gardent le chemin habituel."""
        from jarvis_core.modules.famille.personas import personas
        from ..brain import ai_dialogue
        from jarvis_core.socle.langue.lang import english
        from ..boucle import parole_anticipee as phrases

        if (silent or self._telephone is not None or getattr(self, "_origine", "") == "tablette"
                or getattr(self.orch, "_salon_turn", False) or english() or personas.active_persona() is not None
                or ai_dialogue.active() or os.environ.get("JARVIS_VOIX_PHRASES", "1") == "0"):   # voix.phrase_par_phrase
            return None

        gen0 = self._speech_gen              # une coupure voulue (barge, geste, stop) le change : on se tait

        async def dire(phrase: str) -> None:
            if not self._thinking() or self._speech_gen != gen0:
                parole.arreter()
                return
            ev = await self.orch.speak(phrase)
            if ev.get("type") == "tts_audio" and self._speech_gen == gen0:
                await self._play(ev, narration=True)      # pendant le tour : la fin de voix ne clôt rien
        parole = phrases.ParoleAnticipee(dire)
        return parole

    # ── commentaires pendant une réponse longue ─────────────────────────
    def _thinking(self) -> bool:
        return self._turn_t0 > 0.0

    def _on_tool_result(self, name: str, text: str) -> None:
        self._protected.discard(name.rsplit("__", 1)[-1])
        self._lents_en_cours.discard(name.rsplit("__", 1)[-1])
        if self._telephone is not None:
            return
        self.bridge.emit({"t": "result", "name": name, "text": text[:2500]})

    def _on_tool(self, name: str, args: dict | None = None) -> None:
        if self._telephone is not None:            # tour du téléphone : rien ne s'ouvre ni ne se dit à la maison
            court = name.rsplit("__", 1)[-1]
            self._outils_tour.append(court)
            if court in PROTECTED_TOOLS:
                self._protected.add(court)
            return
        self.bridge.tool(name, _tool_detail(args or {}))
        short = name.rsplit("__", 1)[-1]
        if short in PROTECTED_TOOLS:
            self._protected.add(short)
        # Passer sur une appli ou un autre bureau : l'interface s'efface pour la laisser voir.
        if short in ("window", "open_app", "open_project", "open_url", "search_open") or (short == "browser" and (args or {}).get("action") == "open") \
                or (short == "computer" and "click" in str((args or {}).get("action"))):   # cliquer dans une fenêtre, pas sur l'interface
            self.bridge.emit({"t": "ui_cmd", "cmd": "close"})
        # Demande qui a besoin de l'écran (vidéo, quiz, personnage…) : l'interface s'ouvre et reste.
        elif (short in _VISUAL_TOOLS or (short == "persona" and (args or {}).get("action") == "switch")
              or (short == "studio" and (args or {}).get("action") in ("create", "task"))
              or (short == "plex_play" and (args or {}).get("room") == "interface")):
            self.bridge.emit({"t": "ui_cmd", "cmd": "open"})
        from jarvis_core.modules.corps.soi import presentation

        presentation.observe(name, args)
        # Pendant : la phrase NOMME l'opération réellement lancée (banque dialogues/attente.yaml) ; un titre connu se dit
        # en direct (« Je lance Farscape sur la télé du salon »). Sinon, l'ancienne phrase de l'outil.
        from ..boucle import attente as repliques

        court = name.rsplit("__", 1)[-1]
        self._outils_tour.append(court)
        if repliques.est_lent(name, args):
            self._lents_en_cours.add(court)
        a = args or {}
        if court == "plex_play" and a.get("title") and a.get("room") in ("salon", "chambre"):
            boite = " Comptez une quarantaine de secondes." if a.get("room") == "salon" else ""
            self._maybe_narrate(f"Je lance {a['title']} sur la télé {'du salon' if a['room'] == 'salon' else 'de la chambre'}.{boite}")
            return
        ev = repliques.evenement_outil(name, args)
        if ev:
            self._maybe_narrate_cached(ev)
            return
        phrase = _NARRATION.get(court)
        if phrase:
            self._maybe_narrate(phrase)

    def _maybe_narrate_cached(self, event: str) -> None:
        """Comme _maybe_narrate, avec une phrase PRÉENREGISTRÉE (instantanée, gratuite)."""
        now = time.monotonic()
        if (not self._thinking() or now - self._turn_t0 < _NARRATION_AFTER_S or now - self._last_narr < _NARRATION_GAP_S
                or event in self._narr_said or self._player is not None):
            return
        self._last_narr = now
        asyncio.ensure_future(self._cached_narr(event))

    def _maybe_narrate(self, phrase: str) -> None:
        now = time.monotonic()
        if (
            self._telephone is not None
            or _repond_deja()
            or not self._thinking()
            or now - self._turn_t0 < _NARRATION_AFTER_S
            or now - self._last_narr < _NARRATION_GAP_S
            or phrase in self._narr_said
            or self._player is not None
        ):
            return
        self._last_narr = now
        self._narr_said.add(phrase)
        asyncio.ensure_future(self._narrate(phrase))

    async def _cached_narr(self, event: str) -> bool:
        """Réplique préenregistrée (pack ElevenLabs) pendant la réflexion : instantanée."""
        from ..brain import voix

        t_demande = voix.REGLES.demande()
        cache = getattr(self.orch, "voice_cache", None)
        if self._telephone is not None or cache is None or not self._thinking() or _enrolling() or _repond_deja():
            return False
        if voix.REGLES.refus(event, t_demande, voix_occupee=self._capturing or self._player is not None):
            return False
        ev = cache.play(event, user_role="admin", eviter=list(dict.fromkeys(self._recents_att + voix.REGLES.a_eviter())))
        if not ev:
            return False
        self._recents_att = (self._recents_att + [str(ev.get("text") or "")])[-3:]
        self._last_narr = time.monotonic()
        self._narr_said.add(event)
        logger.info("commentaire préenregistré · %s", event)
        voix.REGLES.commence(ev)
        try:
            await self._play(ev, narration=True)
        finally:
            voix.REGLES.finie()
        return True

    async def _still_working(self, silent: bool = False) -> None:
        # Pendant le brief ou un travail silencieux (caméra), pas de remplissage.
        if silent or _tour_on():
            return
        # 12/10 : la phrase suit la SITUATION (boucle/attente.py). Avant : « ack_working » au hasard (« Je vérifie » pour
        # un prompt) et « Cela demande un peu plus de temps » dès 12 s, même pour une simple recherche.
        from ..boucle import attente as repliques

        await asyncio.sleep(2.0)                     # au-delà de 2 s : une phrase du TYPE de demande
        if self._thinking() and not self._narr_said:
            ev = repliques.evenement_debut(self._situation)
            if not repliques.regard_permis(ev, self._situation, self._outils_tour):
                ev = "att_neutre"
            if not await self._cached_narr(ev):
                await self._cached_narr("att_neutre")
        # « Long » seulement si c'est VRAI : un outil lent tourne (dès 12 s), ou plus de 25 s se sont écoulées ;
        # au plus deux fois (la deuxième 25 s plus tard), jamais collée à une autre phrase.
        dits = 0
        while self._thinking() and dits < 2:
            await asyncio.sleep(1.0)
            ecoule = time.monotonic() - self._turn_t0
            seuil = (_STILL_WORKING_S if self._lents_en_cours else repliques.LONGUE_S) + dits * repliques.LONGUE_S
            if ecoule >= seuil and time.monotonic() - self._last_narr >= _NARRATION_GAP_S:
                await self._cached_narr("att_long")
                dits += 1

    async def _narrate(self, phrase: str) -> None:
        if _enrolling():                              # enregistrement d'une voix : Jarvis se tait
            return
        try:
            ev = await self.orch.speak(phrase)
        except Exception as exc:  # noqa: BLE001
            logger.debug("commentaire : %s", exc)
            return
        if ev.get("type") != "tts_audio" or not self._thinking():
            return
        logger.info("commentaire · « %s »", phrase)
        await self._play(ev, narration=True)

    # ── conversation continue ───────────────────────────────────────────
    def standby(self) -> None:
        """« Mets-toi en veille » : plus d'écoute de suite après cette réponse ; seul « Jarvis » le réveille.
        Le micro reste ouvert (le couper le rendait sourd à son propre nom)."""
        self._standby_once = True
        self._close_followup()
        logger.info("veille : seule « Jarvis » le réveille")

    def _open_followup(self) -> None:
        if getattr(self, "_standby_once", False):
            self._standby_once = False
            self._close_followup()
            self.bridge.state("idle")
            return
        if self.followup_s <= 0 or not self.wake_enabled:
            self._arm_tour()                  # le brief s'enchaîne même sans écoute de suite
            return
        if self._capturing:
            return                            # on l'écoute déjà : pas de fenêtre de suite par-dessus
        # Un personnage peut écouter plus longtemps (révision : le temps de réfléchir).
        from jarvis_core.modules.famille.personas import personas

        act = personas.active_persona()
        window = float((act[1].get("followup_s") if act else None) or self.followup_s)
        from ..brain import ai_dialogue

        if ai_dialogue.active():
            window = ai_dialogue.followup_s()            # dialogue avec une autre IA : on reste à l'écoute entre deux réponses
        # La machine refuse la suite en appel, pendant une vidéo ou micro muet (défaut 5) : l'orbe reste au repos.
        self._ecoute(ecoute.OuvrirSuite(time.monotonic(), window))
        if self._in_followup():
            self.bridge.state("followup")
            self._arm_nudge()
            prise = getattr(self, "_voix_pipecat", None)
            if prise is not None and prise.connectee:      # l'orbe se dit à l'écoute : le micro de Pipecat aussi
                self._suite_pipecat = asyncio.ensure_future(prise.ecouter_la_suite())
        self._arm_tour()

    def _close_followup(self) -> None:
        if self._etat.phase == "followup":
            self._ecoute(ecoute.FermerSuite(time.monotonic()))

    def _in_followup(self) -> bool:
        return self._etat.phase == "followup" and time.monotonic() < self._followup_until

    def _expire_followup(self) -> None:
        """L'échéance est passée (minuterie de la machine, ou bloc du micro) : la suite, ou une écoute jamais lancée,
        se referme."""
        avant = self._etat.phase
        self._ecoute(ecoute.Echeance(time.monotonic()))
        if avant in ("followup", "listening") and self._etat.phase == "idle":
            if not self._thinking() and self._player is None:
                self.bridge.state("idle")

    # ── messages du Core (ce que recevait le HUD) ───────────────────────
    async def on_core_message(self, msg: dict[str, Any]) -> None:
        if self._telephone is not None:            # tour du téléphone : la réponse est gardée pour lui, rien à la maison
            if msg.get("type") == "chat_reply" and msg.get("text"):
                self._last_reply = str(msg["text"])
                from . import journal

                journal.log("jarvis", self._last_reply)
                self._fin_telephone(self._last_reply, terminer=False)   # la fin du tour (_chat) rendra la voix
            elif msg.get("type") in ("tts_audio", "tts_fallback", "tts_skipped") and msg.get("text"):
                self._last_reply = str(msg["text"])  # une réplique sans chat_reply (refus de la Policy…) : gardée
            return
        if msg.get("command") == "set_orb_state":
            st = _STATE_MAP.get(str(msg.get("state") or "idle"), str(msg.get("state") or "idle"))
            # « speaking » n'est vrai que quand le son sort : c'est le
            # lecteur qui le pose, pas l'annonce du Core. Un « idle » du Core
            # ne referme pas une fenêtre de suite en cours.
            if st == "idle" and self._in_followup():
                st = "followup"
            if st != "speaking":
                self.bridge.state(st)
            return
        kind = msg.get("type")
        if kind == "chat_reply" and msg.get("text"):
            self._last_reply = str(msg["text"])
            self._speaking_text = self._last_reply
            if getattr(self, "_t_heard", 0):
                self._t_reply = time.monotonic()
                logger.info("latence · réponse prête %.1f s après ta phrase (réflexion %.1f s) · %s",
                            self._t_reply - getattr(self, "_t_said", self._t_heard), self._t_reply - self._t_heard,
                            getattr(self, "_origine", "voix"))
            from . import journal

            journal.log("jarvis", self._last_reply)
            self.bridge.emit({"t": "text", "role": "jarvis", "text": msg["text"], **self._quiet()})
        elif kind == "tts_audio" and (msg.get("audio_b64") or msg.get("flux")):
            if getattr(self, "_t_reply", 0):
                now, said = time.monotonic(), getattr(self, "_t_said", self._t_reply)
                origine = getattr(self, "_origine", "voix")
                logger.info("latence · voix %.1f s après ta phrase (synthèse %.1f s) · %s", now - said, now - self._t_reply, origine)
                _noter_latence({"origine": origine, "transcription": round(self._t_heard - said, 2) if origine == "voix" else None,
                                "reponse": round(self._t_reply - said, 2), "reflexion": round(self._t_reply - self._t_heard, 2),
                                "voix": round(now - said, 2), "flux": bool(msg.get("flux")),
                                "outils": len(getattr(self, "_outils_tour", None) or []), **_tour_etiquette()})
                self._t_reply = self._t_heard = 0.0
            # La vraie réponse coupe le commentaire en cours.
            if self._narrating:
                await self.stop_speaking()
            asyncio.ensure_future(self._play(msg))
        elif kind in ("tts_fallback", "tts_skipped"):
            # Pas de voix disponible : la réplique part en notification.
            text = str(msg.get("text") or "").strip()
            if text:
                await self._notify(text)
            if msg.get("reason") == "text_only":
                self._open_followup()                # mode texte : la conversation continue, à la voix ou au clavier
            else:
                self.bridge.state("idle")

    async def _notify(self, text: str) -> None:
        proc = await asyncio.create_subprocess_exec(
            "notify-send", "-a", "Jarvis", "Jarvis", text[:500],
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()

    # ── sortie son ──────────────────────────────────────────────────────
    async def stop_speaking(self) -> None:
        if self._dit_par_la_voix and not self._narrating:   # un commentaire d'attente finit : la réponse le suit
            await self._voix_pipecat.se_taire()
        lec = getattr(self, "_lecteur", None)
        if lec is not None:
            lec.arreter()
        p = self._player
        if p is not None and p.returncode is None:
            if self._player_paused:
                try:
                    p.send_signal(signal.SIGCONT)
                except ProcessLookupError:
                    pass
            try:
                p.kill()
            except ProcessLookupError:
                pass

    async def _gesture_pause(self) -> None:
        """✋ : voix de Jarvis, brief, vidéos de l'interface et lecteurs du PC en pause — rien n'est coupé ni perdu."""
        from jarvis_core.modules.corps.soi import presentation

        paused: set[str] = set()
        if self._player is not None and not self._player_paused:
            self._pause_player(safety=600.0)       # reprise par ✊ (filet : 10 min)
            paused.add("voix")
        if presentation._tour["active"] and not presentation._tour["paused"]:
            presentation.tour_pause()
            paused.add("brief")
        if self._media_playing:
            self.bridge.emit({"t": "ui_cmd", "cmd": "media_pause"})
            paused.add("interface")
        if await _playerctl("status") == "Playing":
            await _playerctl("-a", "pause")
            paused.add("lecteurs")
        self._gesture_paused = paused
        logger.info("geste pause · %s", ", ".join(sorted(paused)) or "rien ne jouait")

    async def _gesture_resume(self) -> None:
        """✊ : reprend exactement ce que ✋ avait mis en pause."""
        paused, self._gesture_paused = getattr(self, "_gesture_paused", set()), set()
        logger.info("geste reprise · %s", ", ".join(sorted(paused)))
        if "interface" in paused:
            self.bridge.emit({"t": "ui_cmd", "cmd": "media_play"})
        if "lecteurs" in paused:
            await _playerctl("play")
        if "voix" in paused:
            self._resume_player()
        elif "brief" in paused:
            self._start_turn("reprends")            # le brief reprend (rejoue l'étape si la pause a été longue)

    def _pause_player(self, safety: float = 15.0) -> None:
        """Barge-in candidat : on suspend la lecture, sans la tuer (c'est peut-être son écho)."""
        p = self._player
        if p is None or p.returncode is not None or self._player_paused:
            return
        lec = getattr(self, "_lecteur", None)
        if lec is not None and lec.proc is p:
            lec.pause()                      # gèle pw-cat, le flux ElevenLabs continue dans la file
        else:
            try:
                p.send_signal(signal.SIGSTOP)
            except ProcessLookupError:
                return
        self._player_paused = True
        self.bridge.level(0.0)
        if self.loop is not None:                   # filet : jamais suspendu indéfiniment (15 s pour un barge-in)
            self.loop.call_later(safety, self._resume_player, p)

    def _resume_player(self, only: Any = None) -> None:
        if only is not None and (self._barge_pending or self._capturing):
            # Le filet de 15 s ne doit pas relancer la phrase pendant qu'on écoute encore la coupure.
            if self.loop is not None:
                self.loop.call_later(15.0, self._resume_player, only)
            return
        p = self._player
        if p is None or not self._player_paused or (only is not None and p is not only):
            return
        self._player_paused = False
        lec = getattr(self, "_lecteur", None)
        if lec is not None and lec.proc is p:
            lec.reprendre()
        elif p.returncode is None:
            try:
                p.send_signal(signal.SIGCONT)
            except ProcessLookupError:
                pass
        self.bridge.state("speaking")

    async def _jouer_wav(self, path: str, env: list[float]) -> None:
        """Une phrase entière (WAV) avec pw-play ; l'orbe suit l'enveloppe, le barge-in suspend le processus."""
        self._player = await asyncio.create_subprocess_exec(
            "pw-play", path, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        t0, pos = time.monotonic(), 0.0
        while self._player.returncode is None:
            if self._player_paused:          # barge-in : la position ne bouge pas
                t0 = time.monotonic() - pos
            pos = time.monotonic() - t0
            self._play_pos = pos
            i = int(pos * 30)
            self.bridge.level(env[i] if i < len(env) else 0.0)
            try:
                await asyncio.wait_for(self._player.wait(), 1 / 30)
            except asyncio.TimeoutError:
                pass

    async def _jouer_flux(self, flux: dict[str, Any], env: list[float]) -> bool:
        """Voix en flux continu (12/10, Eleven v4 Turbo) : Jarvis parle pendant qu'ElevenLabs génère (premier son ~0,2 s).
        Le lecteur (pw-cat) devient `self._player` : barge-in, geste ✋ et stop_speaking agissent dessus comme sur pw-play.
        L'enveloppe (orbe, corrélation d'écho) grandit au fil des morceaux. False : rien n'a été joué (repli sur l'entier)."""
        from ..connexions.elevenlabs.client import ElevenLabsLive
        from ..boucle.synthese_flux import TAUX, LecteurFlux, morceaux

        live = ElevenLabsLive()
        brut: list[float] = []
        pas = TAUX // 30

        def morceau(b: bytes) -> None:
            x = np.frombuffer(b[: len(b) // 2 * 2], dtype=np.int16).astype(np.float32)
            n = len(x) // pas
            if n:
                brut.extend(np.sqrt((x[: n * pas].reshape(n, pas) ** 2).mean(axis=1)).tolist())
                pic = float(np.percentile(brut, 95)) or 1.0
                env[:] = list(np.clip(np.array(brut) / pic, 0.0, 1.0))

        lecteur = LecteurFlux(sur_morceau=morceau)
        self._lecteur = lecteur
        tache = asyncio.ensure_future(lecteur.jouer(morceaux(flux["texte"], flux["voix"], flux.get("modele") or live.model_id,
                                                             live._key, live.settings, flux.get("langue"))))  # noqa: SLF001
        try:
            while not tache.done():
                if lecteur.proc is not None and self._player is not lecteur.proc:
                    self._player = lecteur.proc
                self._play_pos = pos = lecteur.position
                i = int(pos * 30)
                self.bridge.level(env[i] if i < len(env) else 0.0)
                await asyncio.sleep(1 / 30)
            await tache
        except Exception as exc:  # noqa: BLE001
            logger.info("voix en flux : %s (%s)", type(exc).__name__, "repli sur la phrase entière" if lecteur.premier_son_s is None else "coupée")
            return lecteur.premier_son_s is not None
        finally:
            if getattr(self, "_lecteur", None) is lecteur:
                self._lecteur = None
        if lecteur.premier_son_s is not None:
            logger.info("voix en flux · premier son %.2f s · %s", lecteur.premier_son_s, flux.get("modele"))
        return lecteur.premier_son_s is not None or lecteur.arrete

    async def _play_par_la_voix(self, ev: dict[str, Any], *, narration: bool) -> None:
        """JARVIS_VOIX=pipecat : UNE SEULE bouche (22/12). Une réponse tapée, un brief, un commentaire sont dits par la voix à part, à la
        suite de ce qu'elle dit déjà. Avant, le Core avait son propre lecteur : deux ou trois Jarvis parlaient ensemble, et le micro
        prenait la voix du Core pour une demande (la voix à part ne connaît que l'écho de ce qu'ELLE a dit)."""
        texte = str(ev.get("text") or (ev.get("flux") or {}).get("texte") or "").strip()
        prise, gen = self._voix_pipecat, self._speech_gen
        if not texte or (narration and not self._thinking()):
            return
        async with self._play_lock:
            interne = self._tour_interne and not narration
            for _ in range(1200 if interne else 200):   # un brief attend la fin de la conversation (2 min), une réponse tapée celle de la phrase
                if gen != self._speech_gen or (narration and not self._thinking()):
                    return
                if not (prise.occupee if interne else prise.etat_voix in ("thinking", "speaking")):
                    break
                await asyncio.sleep(0.1)
            else:
                if interne:
                    await self._notify(texte)
                    return
            self._ecoute(ecoute.VoixDebut(time.monotonic(), texte, narration))
            if gen != self._speech_gen:
                return
            self._speaking_text, self._narrating, self._dit_par_la_voix = texte, narration, True
            self._recent_said.append((time.monotonic(), texte))
            voixlog.log("speak_start", gen=gen, chars=len(texte), voix="pipecat", narration=narration, brief=_tour_on())
            entier = False
            try:
                entier = await prise.dire_jusqu_au_bout(texte)
            finally:
                self._narrating = self._dit_par_la_voix = False
                voixlog.log("speak_end", gen=gen, voix="pipecat", cut=not entier)
                self._ecoute(ecoute.VoixFin(time.monotonic(), narration, tour_en_cours=self._thinking()))
            if narration:
                if self._thinking() and prise.etat_voix != "speaking":
                    self.bridge.state("thinking")
            elif self._dictate_next:
                await self._activer("dictee")
            elif entier and gen == self._speech_gen:
                self._arm_nudge()
                self._arm_tour()                     # la fenêtre de suite, c'est la voix à part qui la tient
            elif _tour_on():
                asyncio.ensure_future(self._reprendre_le_brief())

    def _reponse_dite(self, entiere: bool) -> None:
        """Une réponse dite à la voix est finie : la présentation, la recette ou la séance guidée s'enchaîne, comme au clavier."""
        if self.__dict__.get("_reprise_en_cours"):
            return                                       # coupé en pleine étape : c'est _reprendre_le_brief qui relance
        if entiere:
            self._arm_tour()
        elif _tour_on():
            asyncio.ensure_future(self._reprendre_le_brief())

    async def _reprendre_le_brief(self) -> None:
        """Coupé pendant le brief : on répond d'abord ; la conversation finie, l'étape reprend (sauf « stop », qui l'a mis en pause)."""
        if self.__dict__.get("_reprise_en_cours"):
            return
        self._reprise_en_cours = True
        try:
            await asyncio.sleep(1)
            while self._busy():
                await asyncio.sleep(1)
        finally:
            self._reprise_en_cours = False
        self._tour_rescue()

    async def _play(self, ev: dict[str, Any], *, narration: bool = False, repere: bool = False) -> None:
        """Joue une phrase. `repere` : l'accusé du réveil (« Oui ? ») pendant l'écoute — hors machine à états (ni
        `speaking`, ni fenêtre de suite à la fin), comme le carillon de Cindy."""
        from ..brain import voix
        from ..voice.manager import text_only

        if text_only():                              # mode texte : aucun son, même les répliques enregistrées
            return
        if not repere and getattr(self, "_origine", "") == "tablette" and await self._jouer_sur_tablette(ev):
            return                                   # tour de la tablette : la voix est sortie là-bas
        if self._voix_pipecat is not None:
            for _ in range(0 if narration or repere else 150):     # au démarrage, elle se relie quelques secondes après le Core
                if self._voix_pipecat.connectee:
                    break
                await asyncio.sleep(0.1)
            if self._voix_pipecat.connectee:
                await self._play_par_la_voix(ev, narration=narration)
                return
        flux = ev.get("flux") if not ev.get("audio_b64") else None      # voix en flux continu (boucle/synthese_flux.py)
        wav = base64.b64decode(ev["audio_b64"]) if not flux else b""
        uid = ev.get("utterance_id")
        gen = self._speech_gen
        if not repere and voix.REGLES.joue() and voix.REGLES.a_couper(ev.get("source")):
            # La voix principale arrive pendant une réplique de la banque : la réplique est coupée tout de suite (dans
            # les 120 ms) au lieu de finir avant elle — c'était les « deux Jarvis » enchaînés du 2/11.
            logger.info("réplique coupée : la voix principale commence")
            await self.stop_speaking()
        async with self._play_lock:
            if narration and not self._thinking():
                return  # la réponse est arrivée pendant la synthèse
            if gen != self._speech_gen:
                logger.info("barge · audio périmé non joué")
                return  # tu l'as interrompu pendant qu'il attendait son tour
            texte = str(ev.get("text") or "")
            if not repere:
                # Il prononce lui-même « Jarvis » / « Friday » : la machine tient la garde du nom (ni réveil ni coupure
                # par « Jarvis » pendant cette phrase, ni 1,5 s après).
                self._ecoute(ecoute.VoixDebut(time.monotonic(), texte, narration))
                if gen != self._speech_gen:
                    return                           # on l'écoute : rien ne parle par-dessus
            self._narrating = narration
            self._speaking_text = texte or self._speaking_text
            from ..brain import mission_launch

            mission_launch.hold("speak")              # la bande-son se tait pendant que Jarvis parle
            env = _envelope(wav) if wav else []
            self._play_env, self._play_pos = env, 0.0
            self._plan = plan_parole(texte, len(env) / 30.0 if env else None)
            if self._speaking_text:
                self._recent_said.append((time.monotonic(), self._speaking_text))
            path = ""
            if wav:
                with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                    f.write(wav)
                    path = f.name
            self._player_flux = bool(flux)
            voixlog.log("speak_start", gen=gen, chars=len(self._speaking_text or ""), flux=bool(flux), narration=narration,
                        brief=_tour_on())
            voice = self.orch.voice
            try:
                if voice is not None:
                    voice.on_playback("start", uid)
                self.bridge.state("speaking")
                joue = False
                if flux:
                    joue = await self._jouer_flux(flux, env)
                    if not joue:                     # le flux a échoué avant le premier son : la phrase entière, comme avant
                        from ..connexions.elevenlabs.client import ElevenLabsLive

                        live = ElevenLabsLive()
                        live.model_id = flux.get("modele") or live.model_id
                        wav = await live.synthesize(flux["texte"], voice_id=flux["voix"])
                        env[:] = _envelope(wav)
                        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
                            f.write(wav)
                            path = f.name
                if not joue:
                    await self._jouer_wav(path, env)
            finally:
                voixlog.log("speak_end", gen=gen, heard_s=float(self._play_pos), cut=gen != self._speech_gen,
                            flux=self._player_flux)
                if path:
                    os.unlink(path)
                mission_launch.release("speak")
                self._player = None
                self._player_paused = False
                self._narrating = False
                self.bridge.level(0.0)
                if voice is not None:
                    voice.on_playback("end", uid)
                if not repere:                       # « Oui ? » : la capture demandée suit, rien d'autre
                    self._ecoute(ecoute.VoixFin(time.monotonic(), narration, tour_en_cours=self._thinking()))
                    if narration:
                        if self._thinking():
                            self.bridge.state("thinking")
                    elif voice is None or not voice.speaking:
                        if self._dictate_next:
                            self.bridge.state("idle")
                            await self._activer("dictee")  # « Je vous écoute » dit : la dictée commence
                        elif not self._capturing:  # coupé par l'utilisateur : il parle déjà
                            self._open_followup()
                            if not self._in_followup():
                                self.bridge.state("idle")

    # ── micro (thread) ──────────────────────────────────────────────────
    def _emit(self, fn, *args) -> None:
        if self.loop is not None:
            self.loop.call_soon_threadsafe(fn, *args)

    def _lancer_gestes(self) -> None:
        """Les gestes devant la caméra, une seule fois, dans la boucle du Core (appelé depuis le fil du micro)."""
        if getattr(self, "_gestes_lances", False) or self.loop is None:
            return
        self._gestes_lances = True
        from . import gestures_cam

        self.loop.call_soon_threadsafe(gestures_cam.start, self)

    def _mic_thread(self) -> None:
        threading.Thread(target=self._mic_stall_watch, name="jarvis-mic-garde", daemon=True).start()
        absent = False
        while True:
            if not _have_mic():
                self._lancer_gestes()                  # sans micro, les gestes restent le moyen d'appeler Jarvis
                self._emit(self.bridge.emit, {"t": "mic", "ok": False})
                if not absent:
                    absent = True
                    logger.warning("micro : aucune vraie source (webcam débranchée ?) — nouvel essai toutes les 10 s")
                    voixlog.log("mic_absent")
                time.sleep(10)
                continue
            absent = False
            self._emit(self.bridge.emit, {"t": "mic", "ok": True})
            try:
                self._listen_forever()                 # rend la main quand un périphérique a changé (flux rouvert)
            except Exception as exc:  # noqa: BLE001
                logger.warning("micro interrompu : %s — nouvel essai dans 5 s", exc)
                voixlog.log("mic_error", error=type(exc).__name__)
                self._emit(self.bridge.emit, {"t": "mic", "ok": False})
                time.sleep(5)
            finally:
                self._mic_open = False
                if self._etat.phase == "interrupting":
                    # Le micro est tombé pendant une coupure : la phrase ne reste pas gelée.
                    self._ecoute(ecoute.Ecarte(time.monotonic(), "micro"))

    def _mic_stall_watch(self) -> None:
        """Une lecture du micro bloquée plus de JARVIS_MIC_STALL_S s (PipeWire redémarré, périphérique perdu) : notée et
        montrée sur l'orbe. Rien n'est forcé ici (couper un flux PortAudio depuis un autre fil n'est pas sûr).
        Toutes les JARVIS_MIC_POLL_S s (5), les périphériques sont relus : « sans écho » revérifié à chaque changement
        (défaut 20), et le flux rouvert si les micros ont changé ou si le micro était muet (défaut 5)."""
        since = 0.0
        try:
            poll = float(os.environ.get("JARVIS_MIC_POLL_S") or 5.0)
        except ValueError:
            poll = 5.0
        dernier: tuple[str, tuple[str, ...]] | None = None
        prochain = 0.0
        while True:
            time.sleep(1.0)
            if poll > 0 and time.monotonic() >= prochain:
                prochain = time.monotonic() + poll
                sig = _sources()
                if dernier is not None and sig != dernier:
                    self._peripherique_change(dernier, sig)
                dernier = sig
            h = getattr(self, "_mic_health", None)
            if h is None or not getattr(self, "_mic_open", False):
                since = 0.0
                continue
            if h.stalled():
                if not since:
                    since = h.last_read
                    logger.warning("micro : plus aucune lecture depuis %.0f s (flux bloqué)", time.monotonic() - since)
                    voixlog.log("mic_stall")
                    self._emit(self.bridge.emit, {"t": "mic", "ok": False})
            elif since:
                logger.info("micro : lecture reprise après %.0f s bloqué", h.last_read - since)
                voixlog.log("mic_stall_end", seconds=h.last_read - since)
                self._emit(self.bridge.emit, {"t": "mic", "ok": True})
                since = 0.0

    def _verifier_aec(self, source: str | None = None) -> bool:
        """Le micro lit-il une source « sans écho » ? Relu à l'ouverture ET à chaque changement de source (défaut 20 :
        `jarvis-audio casque` déplace le flux à chaud). Jamais deux annulations d'écho : on ne fait que constater."""
        if micro.source_choisie():                  # ecoute.micro_source : le micro lit CE nœud, pas la source par défaut
            source = micro.source_choisie()
        elif source is None:
            try:
                source = subprocess.run(["pactl", "get-default-source"], capture_output=True, text=True, timeout=5).stdout
            except Exception:  # noqa: BLE001
                source = ""
        aec = "aec" in (source or "")
        avant = self._etat.aec
        self._ecoute(ecoute.Peripherique(time.monotonic(), aec))
        if aec != avant or not getattr(self, "_aec_vu", False):
            self._aec_vu = True
            logger.info("micro %s", "sans écho : coupure à la voix possible" if aec else "normal")
            voixlog.log("aec", on=aec)
            if not aec:
                # 14/10 : sa voix sortait par jarvis_aec_sink mais le micro lisait l'entrée brute — l'annulation ne
                # servait à rien, il s'entendait lui-même. `jarvis-audio salon` remet les deux.
                try:
                    sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True, timeout=5).stdout.strip()
                except Exception:  # noqa: BLE001
                    sink = ""
                if sink.startswith("jarvis_aec"):
                    logger.warning("micro SANS annulation d'écho alors que la voix passe par %s : il s'entendra lui-même "
                                   "(source par défaut ≠ jarvis_aec_source ; `jarvis-audio salon` corrige)", sink)
                    voixlog.log("aec_mismatch", sink=sink)
        return aec

    def _peripherique_change(self, avant: tuple[str, tuple[str, ...]], apres: tuple[str, tuple[str, ...]]) -> None:
        """Source par défaut ou liste des micros changée."""
        logger.info("micro : périphériques changés (source par défaut %s)", "changée" if avant[0] != apres[0] else "inchangée")
        voixlog.log("mic_change", defaut=avant[0] != apres[0], sources=len(apres[1]))
        muet = self._etat.message == "micro_muet"
        self._verifier_aec(apres[0])
        if (avant[1] != apres[1] or muet) and watchdog_enabled():
            # Un micro branché ou retiré, ou un micro muet : on rouvre le flux UNE fois, sans recharger les modèles.
            self._reouvrir.set()

    def _read_block(self, stream: Any) -> np.ndarray:
        """Un bloc du micro (80 ms), compté par la santé du micro (débordements, silence numérique)."""
        block, overflowed = stream.read(BLOCK)
        x = block[:, 0]
        h = self.__dict__.get("_mic_health") or self.__dict__.setdefault("_mic_health", MicHealth())
        verdict = h.feed(x, bool(overflowed))
        n = h.overflow_summary()
        if n:
            logger.info("micro : %d débordement(s) dans la dernière minute (audio perdu : le fil du micro a pris du retard)", n)
            voixlog.log("mic_overflow", count=n, total=h.overflows_total)
        e = self._etat
        now = time.monotonic()
        if verdict == "silence" and e.phase != "listening" and not ecoute.parle(e, now):
            # Défaut 5 (2 032 réouvertures) : signalé UNE fois, la suite d'écoute attend un geste, le flux n'est PAS
            # rouvert en boucle (seulement si un périphérique change), les modèles ne sont jamais rechargés.
            if e.message != "micro_muet":
                logger.warning("micro : silence numérique depuis %.0f s (webcam décrochée ?) — signalé une fois ; la "
                               "suite d'écoute attend un geste, le flux sera rouvert si un périphérique change", h.dead_s)
                voixlog.log("mic_silence", seconds=h.dead_s, reopen=False)
                self._emit(self.bridge.emit, {"t": "mic", "ok": False})
            self._ecoute(ecoute.MicroMuet(now))
        elif e.message == "micro_muet" and getattr(h, "last_peak", 0) > h.peak_dead:
            logger.info("micro : le signal revient")
            voixlog.log("mic_alive")
            self._emit(self.bridge.emit, {"t": "mic", "ok": True})
            self._ecoute(ecoute.MicroVivant(now))
        return x

    def _modeles(self) -> Any:
        """openWakeWord, la coupure de parole (Silero) et la porte de suite (Silero) : chargés UNE fois, gardés à chaque
        réouverture du flux (défaut 5 : openWakeWord était rechargé à chaque réouverture)."""
        mods = self.__dict__.get("_mods")
        if mods is not None:
            return mods
        import types

        from jarvis_core.modules.corps.son.oww_leger import preparer as _oww_leger

        _oww_leger()                       # sans scikit-learn : 0,9 s de moins au démarrage
        from openwakeword.model import Model

        reveil = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        barge: BargeDetector | None = None
        if self.barge_on:
            try:
                barge = BargeDetector.from_env()
                logger.info("barge-in à la voix actif (Silero VAD)")
            except Exception as exc:  # noqa: BLE001
                logger.warning("barge-in à la voix indisponible : %s", exc)
        vad = None
        if os.environ.get("JARVIS_SUITE_VAD", "1").strip() != "0":
            try:
                from ..boucle.coupure import _silero

                vad = _silero()
            except Exception as exc:  # noqa: BLE001
                logger.warning("fenêtre de suite : Silero indisponible (%s), repli sur le volume", exc)
        try:
            prob = float(os.environ.get("JARVIS_SUITE_PROB") or 0.6)
        except ValueError:
            prob = 0.6
        plancher = 0.4 * float(os.environ.get("JARVIS_SPEECH_MIN_RMS", "350"))
        porte = ecoute.PorteSuite(vad, prob=prob, plancher=plancher, block_s=BLOCK / RATE)
        logger.info("écoute : modèles chargés (fenêtre de suite : %s)", porte.mode)
        self._mods = types.SimpleNamespace(reveil=reveil, barge=barge, porte=porte)
        return self._mods

    def _listen_forever(self) -> None:
        import sounddevice as sd

        from jarvis_core.modules.satellites.android import tablette as tablette_reveil  # un même « Hey Jarvis » entendu au PC et par une tablette

        mods = self._modeles()
        model, barge, porte = mods.reveil, mods.barge, mods.porte
        threshold = float(os.environ.get("JARVIS_WAKE_THRESHOLD", "0.5"))
        self._verifier_aec()
        device = os.environ.get("JARVIS_MIC_DEVICE") or None
        noise = 300.0
        from ..voice import speaker_id
        ring: deque[np.ndarray] = deque(maxlen=_RING_BLOCS)   # 2 s toujours gardés : le début de ta phrase
        corr_seen = 0
        was_talking = False
        suite_avant = False
        journal_score = ecoute.JournalScore()
        model.reset()
        self._reouvrir.clear()
        with sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK, device=device) as stream:
            logger.info("micro ouvert · %s", stream.device)
            self._mic_health.last_read = time.monotonic()
            self._mic_open = True
            voixlog.log("mic_open", device=str(stream.device), aec=self._aec)
            if micro.source_choisie():                  # ecoute.micro_source : ce flux lit le nœud choisi
                dirige = micro.diriger(micro.source_choisie())
                logger.info("micro dirigé vers %s (%d flux)", micro.source_choisie(), dirige)
                voixlog.log("mic_source", dirige=dirige)
            if not getattr(self, "_pret_annonce", False):
                # Prêt = le micro écoute. Écrit ici et non à la fin de start() : `import sounddevice` (fil du micro)
                # envoie la sortie d'erreur du processus vers /dev/null pendant l'initialisation de PortAudio (~3 s),
                # et la ligne écrite pendant ce temps se perdait (14/10). Signal du superviseur et de la mesure.
                self._pret_annonce = True
                logger.info("Jarvis bureau prêt · réveil=%s", "on" if self.wake_enabled else "off")
                self._lancer_gestes()                       # ✌️ ✋ ✊ 👍 devant la caméra, une fois l'écoute en place
            while True:
                if self._reouvrir.is_set():
                    logger.info("micro : flux rouvert après un changement de périphérique (modèles gardés)")
                    voixlog.log("mic_reopen")
                    return
                x = self._read_block(stream)
                tap = speaker_id.TAP
                if tap is not None:                 # enrôlement de voix en cours : le micro lui est réservé, rien d'autre n'écoute
                    if time.monotonic() >= self._speaking_until and self._player is None:
                        tap.append(x.copy())        # jamais sa propre voix dans l'empreinte de quelqu'un
                    continue
                now = time.monotonic()
                ring.append(x.copy())
                rms = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
                e = self._etat
                talking = ecoute.parle(e, now)
                if (was_talking and not talking) or self._raz_reveil.is_set():
                    self._raz_reveil.clear()
                    model.reset()                 # après chaque phrase : le tampon du détecteur contient encore sa voix
                was_talking = talking
                if not talking:
                    noise = 0.98 * noise + 0.02 * min(rms, noise * 2)
                if e.echeance is not None and now >= e.echeance:
                    self._emit(self._expire_followup)
                # 25/10 : avec l'annulation d'écho, sa voix ne repasse plus dans le micro : « Jarvis » le coupe pendant
                # qu'il parle, au seuil normal (un vrai « Jarvis » par-dessus sa voix : 0,28 pour un seuil de 0,20).
                # Sans elle, +0,10 (par-dessus sa voix, un vrai « Hey Jarvis » plafonne vers 0,26–0,41, 8/10).
                barge_threshold = float(os.environ.get("JARVIS_BARGE_THRESHOLD")
                                        or (threshold if e.aec else min(0.95, threshold + 0.10)))
                mode = ecoute.ecoute_reveil(e, now) if self.wake_enabled else ""
                score = model.predict(x).get("hey_jarvis", 0.0) if self.wake_enabled else 0.0
                need = max(barge_threshold if (talking or self._player is not None) else threshold,
                           0.5 if _tour_on() else 0.0)
                # Diagnostic : un « presque réveil » est noté (seuil, micro trop loin…), sans audio ni texte.
                if journal_score.noter(score, now):
                    why = ecoute.verdict_reveil(e, now, score, need, mode)
                    logger.info("réveil · score %.2f (seuil %.2f) · %s", score, need, why)
                    voixlog.log("wake_score", score=score, need=need, talking=bool(talking or self._player is not None),
                                verdict=why)
                suite = ecoute.suite_active(e, now)
                if suite != suite_avant:
                    porte.reset()
                    suite_avant = suite
                if mode and score >= need and mode != "coupe" and tablette_reveil.ailleurs():
                    # « Hey Jarvis » dit à une tablette, entendu aussi par le micro du PC : la tablette l'a pris.
                    logger.info("réveil ignoré au PC : une tablette vient d'être réveillée (score %.2f)", score)
                elif mode and score >= need and (mode == "coupe" or self._player is None):
                    if mode != "coupe":
                        tablette_reveil.noter_pc()   # le PC l'a pris : les tablettes l'ignorent quelques secondes
                    # Réveil ; ou, micro sans écho, « Jarvis » pendant qu'il parle : la machine coupe sa voix et la réponse
                    # en cours (sauf garde du nom), puis la capture part avec 2 s de pré-tampon (le mot de réveil, pour
                    # la double vérification).
                    self._ecoute(ecoute.Reveil(now, pendant_voix=mode == "coupe", verifier=_wake_verify()))
                    if self._etat.phase == "listening" and mode == "coupe":
                        logger.info("coupé par le mot de réveil (score %.2f)", score)
                elif barge is not None and talking and self._barge_armed():
                    barge.set_output(self._play_env, self._play_pos, self._plan)
                    if barge.feed(x, rms):
                        self._coupure(stream, barge, ring, rms)
                elif suite and porte.pousser(x, rms, max(float(os.environ.get("JARVIS_SPEECH_MIN_RMS", "350")) + 100,
                                                         noise * 3.5)):
                    # Fenêtre de suite : une voix confirmée par Silero (~400 ms), jamais le volume seul (défaut 11).
                    self._ecoute(ecoute.VoixConfirmee(now))
                if barge is not None:
                    if not talking:
                        barge.reset()
                    if barge.rejected_by_corr != corr_seen:
                        corr_seen = barge.rejected_by_corr
                        voixlog.log("barge_echo", gen=self._speech_gen, corr=float(barge.last_corr), rms=rms,
                                    echo=float(barge.echo))
                if self._ptt.is_set():
                    self._ptt.clear()
                    e = self._etat
                    if e.phase in ("listening", "interrupting") and e.capture == "attente":
                        pre = self._pretampon(e.declencheur, ring, porte)
                        voixlog.log("capture_start", source=e.declencheur, talking=bool(talking), brief=_tour_on())
                        model.reset()
                        ring.clear()
                        porte.reset()
                        self._capture(stream, noise, pre)
                    else:
                        # Une demande de capture que la machine a déjà refermée (2e clic, délai) : ignorée (défaut 21).
                        logger.debug("écoute · capture demandée hors écoute (%s) : ignorée", e.phase)

    def _pretampon(self, declencheur: str | None, ring: deque, porte: Any) -> list[np.ndarray] | None:
        """Ce qui part avec la capture : le mot de réveil (2 s), la coupure (≈ 1,6 s), la suite (≈ 1 s)."""
        if declencheur in ("reveil", "reveil_coupe"):
            return list(ring)
        if declencheur == "barge":
            pre, self._barge_pre = self._barge_pre, []
            return pre or list(ring)[-_BARGE_PRE_BLOCS:]
        if declencheur == "suite":
            return porte.pretampon() or list(ring)[-12:]
        return None

    def _coupure(self, stream: Any, barge: BargeDetector, ring: deque, rms: float) -> None:
        """Un candidat Silero pendant sa voix (barge.py) : la lecture se met en pause, `VerifCoupure` écoute 0,5 s en
        ignorant 120 ms, puis la machine reprend la phrase ou coupe pour de bon (hors brief) avec ~1,6 s de pré-tampon."""
        now = time.monotonic()
        self._barge_rms, self._barge_echo = float(barge.last_peak or rms), float(barge.echo)
        pre = list(ring)[-_BARGE_PRE_BLOCS:]
        self._ecoute(ecoute.CoupureCandidat(now))
        voixlog.log("barge_candidate", gen=self._speech_gen, prob=float(barge.last_prob), rms=self._barge_rms,
                    echo=self._barge_echo, pos=float(self._play_pos), sustain_ms=barge.sustain_ms,
                    brief=_tour_on(), flux=self._player_flux)
        verif = VerifCoupure(self._barge_rms, self._barge_echo, block_s=BLOCK / RATE)
        chunks: list[np.ndarray] = []
        decision = None
        while decision is None and self._etat.phase == "interrupting":
            x = self._read_block(stream).copy()
            chunks.append(x)
            decision = verif.feed(barge.voix(x))
        if self._etat.phase != "interrupting":
            return                                   # la machine a déjà tranché (clic, micro muet…)
        if decision != "garder":
            logger.info("barge · écho court (%d blocs de voix, rms %.0f, écho %.0f) · reprise", verif.voix,
                        self._barge_rms, self._barge_echo)
            voixlog.log("barge_rejected", gen=self._speech_gen, reason="écho court", words=0, brief=_tour_on())
            self._ecoute(ecoute.CoupureReprise(time.monotonic()))
            barge.resumed()
            return
        definitive = self._coupure_acoustique()
        self._barge_pre = pre + chunks
        self._ecoute(ecoute.CoupureConfirmee(time.monotonic(), definitive=definitive))
        logger.info("barge · coupure %s (rms %.0f, écho %.0f)", "définitive" if definitive else "provisoire (brief)",
                    self._barge_rms, self._barge_echo)
        voixlog.log("barge_cut", gen=self._speech_gen, rms=self._barge_rms, echo=self._barge_echo,
                    pos=float(self._play_pos), brief=_tour_on(), final=definitive)

    def _barge_armed(self) -> bool:
        return self.wake_enabled and not self._dictate_next and ecoute.coupure_armee(self._etat)

    def _endpoint_vad(self) -> Any:
        """Silero pour la fin de parole (JARVIS_ENDPOINT_VAD=1), chargé une fois ; None = seuil de volume."""
        if not hasattr(self, "_ep_vad"):
            self._ep_vad = endpoint.load_vad()
            if self._ep_vad is not None:
                logger.info("fin de parole : Silero VAD actif (secours : seuil de volume)")
        return self._ep_vad

    def _speaker_ident(self) -> Any:
        """Identification du locuteur (JARVIS_SPEAKER_ID=1), chargée une fois ; None = inactive."""
        if not hasattr(self, "_spk_ident"):
            from ..voice import speaker_id

            if not speaker_id._RELOAD:            # un nouvel enrôlement → profils relus au prochain énoncé
                speaker_id._RELOAD.append(lambda: self.__dict__.pop("_spk_ident", None))
            try:
                self._spk_ident = speaker_id.load_identifier()
            except Exception as exc:  # noqa: BLE001
                logger.warning("empreinte vocale : chargement impossible (%s), inactive", type(exc).__name__)
                self._spk_ident = None
        return self._spk_ident

    async def _who(self, wav: bytes) -> Any:
        """Qui parle ? Calculé sur la machine, avant tout envoi au STT."""
        from ..voice import speaker_id

        if not speaker_id.enabled():
            return speaker_id.INACTIVE

        def run() -> Any:
            ident = self._speaker_ident()
            return speaker_id.INACTIVE if ident is None else ident.identify(speaker_id.wav_bytes_to_pcm(wav))

        try:
            return await asyncio.to_thread(run)
        except Exception as exc:  # noqa: BLE001
            logger.warning("empreinte vocale : %s", type(exc).__name__)
            return speaker_id.Verdict("erreur")

    def _capture(self, stream: Any, noise: float, preroll: list[np.ndarray] | None = None) -> None:
        """Enregistre jusqu'au silence (JARVIS_END_SILENCE ; 2 s en dictée)."""
        from ..brain import mission_launch

        dictation = self._etat.declencheur == "dictee"
        self._emit(self._cancel_nudge)
        self._emit(mission_launch.hold, "listen")     # on parle à Jarvis : la bande-son se tait
        try:
            self._record(stream, noise, preroll, dictation)
        finally:
            if self._etat.capture == "en_cours":       # exception pendant la capture : l'écoute ne reste pas ouverte
                self._ecoute(ecoute.CaptureFin(time.monotonic(), parle=False, annulee=True))
            self._emit(mission_launch.release, "listen")

    def _record(self, stream: Any, noise: float, preroll: list[np.ndarray] | None, dictation: bool) -> None:
        self._cancel_listen.clear()
        e = self._etat
        barge = e.phase == "interrupting" or e.declencheur == "barge"
        # Réveillé par « Hey Jarvis » : le pré-tampon contient le mot de réveil (double vérification), il ne compte pas
        # comme la demande ; on laisse jusqu'à 5 s de pause avant la vraie demande au lieu de couper au premier silence.
        after_wake = e.declencheur in ("reveil", "reveil_coupe", "reveil_seul") and not dictation
        self._ecoute(ecoute.CaptureDebut(time.monotonic()))
        self._emit(self.bridge.state, "dictating" if dictation else "listening")
        # Plus de coupure dure à 15 s (défaut 10) : une phrase longue va jusqu'à JARVIS_CAPTURE_MAX_S (60 s).
        end_silence, no_speech, max_len = (2.0, 8.0, 120.0) if dictation else (endpoint.end_silence(), 5.0, _capture_max_s())
        from ..brain import ai_dialogue

        # « Hey Jarvis », puis on attend qu'il réponde (10/11) : sans parole après le réveil, le pré-tampon est transcrit
        # pour y retrouver son nom, et il répond « Oui ? ». L'attente est courte, sinon sa réponse arrive trop tard ;
        # la demande dite entre-temps est dans le tampon de la capture suivante.
        seul = after_wake and e.declencheur == "reveil" and bool(preroll) and self.loop is not None
        if seul:
            no_speech = _reveil_attente_s()
        if ai_dialogue.active() and not dictation:       # l'autre IA marque des pauses : on attend la fin de sa phrase
            end_silence, no_speech, max_len = ai_dialogue.silence_s(), 20.0, 90.0
        if barge:
            # Les enceintes sont déjà muettes : pas besoin d'1,5 s de silence avant de savoir si c'était de l'écho.
            end_silence = min(end_silence, float(os.environ.get("JARVIS_BARGE_END_SILENCE", "0.55")))
        thresh = max(float(os.environ.get("JARVIS_SPEECH_MIN_RMS", "350")), noise * 2.5)   # voix faible ou lointaine
        chunks: list[np.ndarray] = list(preroll or [])
        # Silero décide de la fin de parole si JARVIS_ENDPOINT_VAD=1, sinon (ou s'il manque) le seuil de volume.
        # Après « Hey Jarvis », Silero est moins exigeant (endpoint.wake_prob) : le mot de réveil a déjà décidé.
        # Fin de tour : silence court si la voix a baissé, long sinon ; en barge-in (enceintes muettes) un seul, court.
        ep = endpoint.Endpointer(self._endpoint_vad(), thresh, silence_s=end_silence, block_s=BLOCK / RATE,
                                 silence_max_s=end_silence if (barge or dictation) else None,
                                 prob=endpoint.wake_prob() if after_wake else None)
        ep.spoke, t0 = bool(preroll) and not after_wake, time.monotonic()
        ignore_until = t0 + 0.2 if after_wake else 0.0
        # Phrase longue : transcrite par morceaux coupés sur une pause, pendant qu'elle continue. Si la fin échoue, la
        # partie déjà transcrite part quand même (défaut 10). Jamais avec l'empreinte vocale : rien ne sort avant de
        # savoir qui parle.
        from ..voice import speaker_id

        seg_s = _segment_s()
        segmenter = self.loop is not None and seg_s > 0 and not speaker_id.enabled()
        segments: list[Any] = []
        seg_debut = 0
        plafond = False
        while not self._cancel_listen.is_set():
            x = self._read_block(stream).copy()
            chunks.append(x)
            rms = float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))
            self._emit(self.bridge.level, min(1.0, rms / (thresh * 4)))
            done = ep.feed(x, rms, listening=time.monotonic() >= ignore_until)
            elapsed = time.monotonic() - t0
            if done or (not ep.spoke and elapsed > no_speech):
                break
            if elapsed > max_len:
                plafond = True
                break
            if (segmenter and ep.spoke and ep.silent >= 0.24
                    and (len(chunks) - seg_debut) * BLOCK / RATE >= seg_s):
                wav_seg = _wav_bytes(np.concatenate(chunks[seg_debut:]))
                seg_debut = len(chunks)
                segments.append(asyncio.run_coroutine_threadsafe(self._stt_morceau(wav_seg), self.loop))
        spoke = ep.spoke
        cancelled = self._cancel_listen.is_set()
        voixlog.log("capture_end", spoke=spoke, seconds=time.monotonic() - t0, barge=barge, dictation=dictation,
                    silero=ep.using_vad, max_p=float(ep.max_p), max_rms=float(ep.max_rms), thresh=thresh,
                    cancelled=cancelled, prob=float(ep.prob), wake=after_wake,
                    fin_douce=bool(ep.fin_douce), silence_s=float(ep.silence_requis()), plafond=plafond,
                    morceaux=len(segments))
        self._emit(self.bridge.level, 0.0)
        self._t_said = time.monotonic()               # fin de la phrase : départ du chrono de latence
        if not spoke and not cancelled:
            logger.info("rien entendu · Silero max %.2f (seuil %.2f) · volume max %.0f (seuil %.0f)",
                        ep.max_p, ep.prob, ep.max_rms, thresh)
        if plafond:
            logger.info("phrase de plus de %.0f s : la capture s'arrête, tout ce qui a été dit est transcrit", max_len)
        if seul and not spoke and not cancelled:
            # Rien après le mot de réveil : était-ce bien lui ? Le pré-tampon seul part en transcription ; « Jarvis » dedans
            # → « Oui ? » et l'écoute reste ouverte (réveil seul) ; sinon faux réveil, sans bruit, comme avant.
            logger.info("rien après le réveil : vérification du mot de réveil dans le pré-tampon")
            self._ecoute(ecoute.CaptureFin(time.monotonic(), parle=True, annulee=False))
            # Tout part : les 2 s d'avant ET ce qui a suivi (le réveil se déclenche parfois au milieu du mot).
            wav_reveil = _wav_bytes(np.concatenate(chunks))
            _garder_reveil(wav_reveil)
            fut = asyncio.run_coroutine_threadsafe(self._transcribe_and_chat(wav_reveil, False, False), self.loop)
            fut.add_done_callback(lambda f: f.cancelled() or not f.exception() or
                                  logger.error("vérification du réveil : %r", f.exception()))
            return
        self._ecoute(ecoute.CaptureFin(time.monotonic(), parle=spoke, annulee=cancelled))
        if not spoke or cancelled:
            self._dictate_next = False
            for f in segments:
                f.cancel()
            if barge:
                return                               # la machine a repris la phrase, ou ouvert la suite
            self._emit(self.bridge.state, "idle")
            if not cancelled:
                self._emit(self._tour_rescue)          # réveil à vide pendant le brief : le brief ne doit pas rester muet
            return
        wav = _wav_bytes(np.concatenate(chunks))
        reste = _wav_bytes(np.concatenate(chunks[seg_debut:])) if segments and seg_debut < len(chunks) else None
        if self.loop is not None:
            fut = asyncio.run_coroutine_threadsafe(
                self._transcribe_and_chat(wav, dictation, barge, segments=segments or None, reste=reste), self.loop)
            fut.add_done_callback(lambda f: f.cancelled() or not f.exception() or
                                  logger.error("tour de parole : %r", f.exception()))

    async def _stt_morceau(self, wav: bytes) -> str:
        from ..boucle.transcription import transcribe

        return await transcribe(wav, os.environ.get("JARVIS_STT_LANGUAGE", "fr"))

    async def _transcrire(self, wav: bytes, segments: list[Any] | None = None,
                          reste: bytes | None = None) -> tuple[str, str]:
        """La transcription ; d'une phrase longue, la suite des morceaux. Si la fin échoue, la partie déjà transcrite
        est rendue (au lieu de tout perdre). → (texte, erreur)."""
        from ..boucle.transcription import transcribe

        lang = os.environ.get("JARVIS_STT_LANGUAGE", "fr")
        if not segments:
            try:
                return await transcribe(wav, lang), ""
            except Exception as exc:  # noqa: BLE001
                logger.warning("STT : %s", exc)
                return "", type(exc).__name__
        parts: list[str] = []
        err = ""
        for f in segments:
            try:
                parts.append(await asyncio.wrap_future(f))
            except Exception as exc:  # noqa: BLE001
                err = type(exc).__name__
                logger.warning("STT (morceau) : %s", exc)
        if reste:
            try:
                parts.append(await transcribe(reste, lang))
            except Exception as exc:  # noqa: BLE001
                err = type(exc).__name__
                logger.warning("STT (fin de phrase) : %s", exc)
        texte = " ".join(p.strip() for p in parts if p and p.strip())
        if err and texte:
            logger.warning("STT : une partie de la phrase n'a pas été transcrite (%s) ; la partie transcrite est envoyée", err)
            voixlog.log("stt_partiel", error=err, morceaux=len(segments) + (1 if reste else 0))
        return texte, err

    def _said_recently(self) -> list[str]:
        """La phrase en cours + ses dernières phrases des 30 dernières secondes (le micro réentend aussi leur queue)."""
        now = time.monotonic()
        out = [t for ts, t in self._recent_said if now - ts <= 30.0]
        if self._speaking_text and self._speaking_text not in out:
            out.append(self._speaking_text)
        return out or [self._speaking_text]

    async def _barge_confirm(self, text: str) -> str | None:
        """Après la transcription d'une coupure de parole. None = rien à envoyer (la phrase a repris, ou il se tait et
        écoute) ; sinon la demande, mot de réveil retiré, que l'appelant envoie.

        Coupure provisoire (brief, phase `interrupting`) : la transcription tranche — sa propre phrase réentendue, du
        vide ou une conversation de la pièce font reprendre la phrase, sauf une voix nettement au-dessus de l'écho.
        Coupure définitive (`listening`, déclencheur barge) : la machine classe (vide, écho, mot de pause, demande)."""
        folded = _fold(text)
        control = bool(_TOUR_CONTROL.search(folded))
        echo = False
        if text and not control:                  # « attends », « stop »… ne sont jamais de l'écho
            is_echo = getattr(self.orch, "is_echo_of_recent_speech", None)
            echo = looks_like_echo(text, self._said_recently()) or bool(is_echo and is_echo(text))
        # Pendant le brief, même règle que pour toute capture : sans « Jarvis / Friday », « brief », « projet »
        # ou une commande, c'est une conversation dans la pièce — il continue.
        ambiance = bool(text) and _tour_on() and not control and not _BRIEF_ADDRESSED.search(folded)
        finale = self._coupure_finale
        a_classer = text
        if self._etat.phase == "interrupting":
            if not text or echo or ambiance:
                why = "écho" if echo else "ambiance du brief" if ambiance else "vide"
                if coupure_nette(float(self._barge_rms), float(self._barge_echo)) and not echo:
                    # Voix nette : on ne rejoue pas la suite parce que le texte est vide ou à côté (doc Voice).
                    logger.info("barge · coupure tenue (%s) · « %s »", why, (text or "")[:60])
                    voixlog.log("barge_confirmed", gen=self._speech_gen, words=len((text or "").split()),
                                control=False, hold=True, protected=False, brief=_tour_on(), final=False)
                    await self._ecoute_async(ecoute.CoupureConfirmee(time.monotonic(), definitive=True))
                    a_classer = ""
                else:
                    logger.info("barge · rejeté (%s) · « %s » · lecture reprise", why, (text or "")[:60])
                    voixlog.log("barge_rejected", gen=self._speech_gen, reason=why, words=len((text or "").split()),
                                brief=_tour_on())
                    await self._ecoute_async(ecoute.Ecarte(time.monotonic(), "echo" if echo else "ambiance" if ambiance else "vide"))
                    return None
            else:
                await self._ecoute_async(ecoute.CoupureConfirmee(time.monotonic(), definitive=True))
        elif finale and echo:
            # Avec l'annulation d'écho, sa voix ne devrait plus revenir par le micro : à surveiller.
            logger.warning("barge · sa propre phrase transcrite après la coupure : « %s »", text[:60])
            voixlog.log("echo_malgre_aec", gen=self._speech_gen, words=len(text.split()))
        effets = await self._ecoute_async(ecoute.Entendu(a_classer, time.monotonic(), echo=echo))
        envoi = next((x.texte for x in effets if x.nom == "envoyer"), None)
        if envoi is None:
            logger.info("barge · rien à envoyer (%s) · il écoute", next((x.verdict for x in effets if x.nom == "journal"), "?"))
            return None
        logger.info("barge · confirmé · « %s »", envoi[:80])
        voixlog.log("barge_confirmed", gen=self._speech_gen, words=len(envoi.split()), control=control,
                    hold=False, protected=self._protege(), brief=_tour_on(), final=finale)
        if self._protege():
            busy = ", ".join(sorted(self._protected))
            logger.info("barge · outil protégé en cours (%s) : cerveau non interrompu", busy)
            asyncio.ensure_future(self._after_turn(self._turn, envoi))
            return None
        if _tour_on() and not control:
            self._start_turn(envoi, hint="[Consigne interne : on t'a interrompu pendant le brief. Réponds à la demande ; "
                                         "le brief est en pause, propose en une phrase de le reprendre avec « reprends ».]")
            return None
        return envoi

    async def _after_turn(self, turn: asyncio.Task, text: str) -> None:
        """Une action protégée tourne : on la laisse finir, puis on traite ta demande."""
        await self._say_now("Je termine l'action en cours, puis je m'occupe de votre demande.")
        await asyncio.wait({turn}, timeout=180)
        self._start_turn(text)                    # le compte rendu de l'action est dit avant ta réponse

    async def _interrupt_brain(self) -> None:
        """Coupé en pleine réflexion : on abandonne la réponse en cours."""
        if not self._thinking():
            return
        if self._turn is not None and not self._turn.done():
            self._turn.cancel()
        from ..brain import agent_brain_enabled

        if agent_brain_enabled():
            from jarvis_core.socle.moteur.moteur import choisir_moteur

            await choisir_moteur().interrompre()
        self._turn_t0 = 0.0

    async def _transcribe_and_chat(self, wav: bytes, dictation: bool = False, barge: bool = False, *,
                                   segments: list[Any] | None = None, reste: bytes | None = None) -> None:
        from ..voice import speaker_id as speaker_id_mod

        from ..brain import ai_dialogue

        self._dictate_next = False
        if not dictation and not barge:
            from jarvis_core.modules.satellites.android import tablette

            if tablette.pour_une_tablette():
                # Le même « Hey Jarvis » a réveillé une tablette (son son arrive après celui du micro du PC) : c'est à
                # elle qu'on parlait. Le PC écarte sa capture ; la tablette répond, et affiche, seule.
                logger.info("capture du PC écartée : la demande était pour une tablette")
                await self._ecoute_async(ecoute.Ecarte(time.monotonic(), "tablette"))
                self.bridge.state("idle")
                return
        self.bridge.state("thinking")
        e0 = self._etat
        barge = barge or e0.phase == "interrupting" or e0.declencheur == "barge"
        who = await self._who(wav)
        speaker_id_mod.set_last(who)                                 # les gardes (enfant, accords) suivent CETTE voix
        # Barge-in : le pré-roll contient encore la voix de Jarvis, l'empreinte dit souvent « jarvis »
        # alors que c'est samir (« stop », une vraie demande). On transcrit. _barge_confirm reprend si c'est l'écho.
        # Une autre IA enrôlée ne coupe toujours pas, sauf pendant un dialogue voulu.
        if barge and who.status == "jarvis":
            speaker_id_mod.set_last(speaker_id_mod.Verdict("trop_court"))
        elif not who.addressed and not (who.status in ("ia", "inconnu") and ai_dialogue.active()):
            logger.info("voix ignorée · %s", who.log())              # ni transcription ni envoi : rien ne sort
            voixlog.log("voice_ignored", status=who.status, barge=barge)
            await self._ecoute_async(ecoute.Ecarte(time.monotonic(), "voix_ignoree"))
            if not barge:
                self.bridge.state("idle")
                self._tour_rescue()
            return
        if who.status != "inactif":
            logger.info("locuteur · %s", who.log())
        t_stt = time.monotonic()
        text, stt_err = await self._transcrire(wav, segments, reste)
        text = (text or "").strip()
        voixlog.log("stt", ms=round((time.monotonic() - t_stt) * 1000), audio_s=max(0, len(wav) - 44) / 2 / RATE,
                    words=len(text.split()), error=stt_err, barge=barge, morceaux=len(segments or []))
        if barge:
            envoi = await self._barge_confirm(text)
            if envoi is not None:
                await self._envoyer(envoi, who)
            return
        now = time.monotonic()
        if dictation:
            await self._ecoute_async(ecoute.Ecarte(now, "dictee" if text else "vide", len(text)))
            if text:
                await self._type(text)
            else:
                self.bridge.state("idle")
            return
        if not text:
            logger.info("transcription vide · %.1f s d'audio · rien n'est envoyé", max(0, len(wav) - 44) / 2 / RATE)
            await self._ecoute_async(ecoute.Entendu("", now))
            self.bridge.state("idle")
            self._tour_rescue()
            return
        self._t_heard, self._origine = time.monotonic(), "voix"
        canaux.entrer(canaux.adaptateurs.voix())             # chaîne des canaux (8c) : VOIX à l'entrée du tour
        self.bridge.cible = ""                       # une phrase dite au PC : ses réponses s'affichent au PC
        logger.info("entendu · « %s » (transcription %.1f s)", text[:80], self._t_heard - getattr(self, "_t_said", self._t_heard))
        folded = _fold(text)
        # Capture ouverte sans mot de réveil (fenêtre de suite) pendant le brief : seules les commandes comptent.
        if (self._etat.declencheur == "suite" and _tour_on()
                and not (_TOUR_CONTROL.search(folded) or (BRIEF_FIXES and addressed_to_brief(folded)))):
            logger.info("brief : « %s » ignoré (pas une commande de contrôle)", text[:60])
            await self._ecoute_async(ecoute.Ecarte(now, "ambiance", len(text)))
            self.bridge.state("idle")
            self._tour_rescue()
            return
        if ai_dialogue.active():
            await self._ecoute_async(ecoute.Entendu(text, now, brut=True))
            await self._dialogue_turn(text)               # une autre IA parle : donnée étiquetée, jamais un ordre
            return
        if _tour_on() and not (_BRIEF_ADDRESSED.search(folded) or addressed_to_brief(folded) or _TOUR_CONTROL.search(folded)):
            # Brief en cours : une conversation dans la pièce n'est PAS une demande (elle le mettait en pause à tout bout de champ).
            logger.info("brief : « %s » ignoré (ambiance : ni Jarvis/Friday ni commande)", text[:60])
            await self._ecoute_async(ecoute.Ecarte(now, "ambiance", len(text)))
            self.bridge.state("idle")
            self._tour_rescue()
            return
        # La machine classe : mot de réveil retiré (et vérifié après un réveil), « Hey Jarvis » seul, mot de sortie,
        # mot de pause, bruit, ou demande à envoyer.
        effets = await self._ecoute_async(ecoute.Entendu(text, now))
        verdict = next((x.verdict for x in effets if x.nom == "journal"), "")
        envoi = next((x.texte for x in effets if x.nom == "envoyer"), None)
        if any(x.nom == "accuser_reveil" for x in effets):
            logger.info("mot de réveil seul : j'écoute la demande")
            await self._accuser_reveil()
            return
        if envoi is not None:
            await self._envoyer(envoi, who)
            return
        if not effets:
            logger.info("transcription arrivée après la fin de l'écoute : rien n'est envoyé")
            return
        if verdict == "faux_reveil":
            logger.info("faux réveil : « Jarvis » absent de la phrase transcrite, rien n'est envoyé")
        elif verdict == "sortie":
            logger.info("fin de conversation")
        elif verdict == "pause":
            logger.info("mot de pause : il se tait et n'envoie rien")
        self.bridge.state("idle")
        if verdict in ("faux_reveil", "vide"):
            self._tour_rescue()

    async def _envoyer(self, text: str, who: Any) -> None:
        """La demande retenue par la machine : dictée demandée, ou tour de parole."""
        if _DICTATE_RX.match(_fold(text)):
            await self._start_dictation()
            return
        from ..socle.securite import project_policy

        # Parole entendue (jamais un geste) : accord possible, seulement d'un adulte reconnu si l'empreinte est active.
        project_policy.heard(text, trusted=who.sensitive_ok)
        self._start_turn(text, hint=self._declare_speaker(who))

    async def _accuser_reveil(self) -> None:
        """« Hey Jarvis » seul : « Oui ? » (la réplique du jour la première fois), puis une nouvelle capture."""
        today = time.strftime("%Y-%m-%d")
        mark = Path.home() / ".local/state/jarvis/premier-reveil"   # sur disque : un redémarrage ne le rejoue pas
        try:
            first = mark.read_text(encoding="utf-8").strip() != today
        except OSError:
            first = True
        if first:
            try:
                mark.parent.mkdir(parents=True, exist_ok=True)
                mark.write_text(today, encoding="utf-8")
            except OSError:
                pass
        if (not (first and await self.say_cached("wake_ack_first_of_day", repere=True))
                and not await self.say_cached("wake_ack", repere=True)):
            ev = await self.orch.speak(__import__("jarvis_core.socle.langue.lang", fromlist=["tr"]).tr("Oui ?", "Yes?"))
            if ev.get("type") == "tts_audio":
                await self._play(ev, repere=True)
        e = self._etat
        if e.phase == "listening" and e.capture == "attente":
            self._ptt.set()                           # la capture de la demande (sans le « Oui ? » en pré-tampon)

    def _declare_speaker(self, who: Any) -> str:
        """Le locuteur reconnu à la voix devient l'interlocuteur (personas) ; consigne interne pour le cerveau."""
        if who.status == "inactif":
            return ""
        from jarvis_core.modules.famille.personas import personas

        if who.status == "connu" and who.owner:
            personas.set_speaker(None)                 # None = samir, le propriétaire
            self._voice_speaker = False
            return ""
        if who.status == "connu" and personas.find_person(who.name):
            personas.set_speaker(who.name, par_voix=True)
            self._voice_speaker = True                 # posé par la voix : il ne vaut que tant que la voix le confirme
        elif getattr(self, "_voice_speaker", False):
            personas.set_speaker(None)                 # voix incertaine : on n'hérite pas du locuteur reconnu avant
            self._voice_speaker = False
        if who.status == "connu":
            role = "adulte du foyer" if who.adult else "enfant"
            return f"[Voix reconnue : {who.name} ({role}).]"
        return ("[Voix non identifiée avec certitude : aucune action sensible (envoi, achat, suppression, déploiement, "
                "porte) sur cette seule demande.]")

    async def _reprendre_travaux(self) -> list[str]:
        """Après un redémarrage, ce qui travaillait REPART TOUT SEUL, là où il en était : projets de l'orchestrateur (chaque
        agent sur son lot, travail non commité gardé) et tâches de Claude Code (relancées sur ce qui est déjà modifié).
        → noms repris (l'annonce est faite par cycle.demarrage)."""
        from jarvis_core.modules.dev.sessions import orchestrateur_tools
        from jarvis_core.modules.dev.sessions import studio_tools

        repris: list[str] = []
        try:
            repris += await orchestrateur_tools.reprendre_apres_redemarrage()
        except Exception:  # noqa: BLE001 — une reprise ratée ne bloque jamais le démarrage
            logger.exception("reprise des projets de l'orchestrateur")
        for name, info in studio_tools.interrompues().items():
            consigne = str(info.get("consigne") or "")
            ok = False
            try:
                ok = await studio_tools.reprendre(name, info)
            except Exception:  # noqa: BLE001
                logger.exception("reprise de la tâche %s", name)
            studio_tools._remember(name, "Interrompu", f"Le {info.get('debut', '?')}, la tâche « {consigne[:300]} » a été coupée "
                                   f"par un redémarrage du Core ; {'reprise automatiquement' if ok else 'PAS reprise (trop de reprises ou erreur)'}.")
            logger.info("studio · tâche interrompue au redémarrage : %s · %s", name, "reprise" if ok else "non reprise")
            if ok:
                repris.append(name)
            else:
                await self.announce(f"Le travail sur {name} a été interrompu et je ne l'ai pas relancé : {consigne[:90]}. "
                                    "Ce qu'il avait modifié est resté. Dites-moi si je le reprends.")
        return repris

    async def _dialogue_turn(self, text: str) -> None:
        """Dialogue avec une autre IA : fin du dialogue, fragment ignoré, ou réponse (court, avec une question)."""
        from ..brain import ai_dialogue

        if ai_dialogue.is_stop(text):
            ai_dialogue.stop("demande")
            logger.info("dialogue IA · terminé à la demande")
            self._close_followup()
            await self._say_now("Dialogue terminé.")
            return
        if not ai_dialogue.worth_answering(text):
            logger.info("dialogue IA · fragment ignoré · « %s »", text[:40])
            self._open_followup()                        # on continue d'écouter l'autre IA
            return
        ai_dialogue.touch()
        logger.info("dialogue IA · %s · « %s »", ai_dialogue.partner(), text[:80])
        self.bridge.emit({"t": "text", "role": "user", "text": text, "who": ai_dialogue.partner()})
        self._start_turn(ai_dialogue.frame(text), silent=True)    # (aucune consigne orale prise en compte, aucun fastpath)

    # ── dictée ──────────────────────────────────────────────────────────
    async def _start_dictation(self) -> None:
        logger.info("dictée demandée")
        self._dictate_next = True
        ev = await self.orch.speak("Je vous écoute.")
        if ev.get("type") == "tts_audio":
            await self._play(ev)  # sa fin déclenche la capture
        else:
            self._ptt.set()

    async def _type(self, text: str) -> None:
        """Écrit la dictée dans la fenêtre active (l'orbe ne prend jamais le focus)."""
        logger.info("dictée · %d caractères", len(text))
        self.bridge.emit({"t": "text", "role": "user", "text": f"✎ {text}"})
        proc = await asyncio.create_subprocess_exec(
            "wtype", "--", text,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _, err = await proc.communicate()
        if proc.returncode != 0:
            logger.warning("dictée : wtype a échoué (%s)", err.decode(errors="replace")[:120])
            await self._notify("Dictée non écrite : " + text)
        self.bridge.state("idle")
