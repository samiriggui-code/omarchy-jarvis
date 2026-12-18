"""Voix en FLUX CONTINU (préparé le 12/10, pas encore branché) : Jarvis commence à parler pendant que la phrase se génère.

Pourquoi : Eleven v4 Turbo dit mieux le français que Flash v2.5, au même prix par caractère (×0,5, API officielle), mais
par l'appel « fichier entier » utilisé aujourd'hui il met 4,6 à 6 s pour une réponse de 187 caractères (Flash : 0,6 s).
En flux (`/text-to-speech/{voix}/stream`), le premier son arrive en 0,32 s et tout le son bien plus vite qu'il ne se
dit (2,3 s pour 13,7 s de parole) : aucun trou. Mesuré le 12/10.

Deux pièces, indépendantes du reste du Core :
  - `morceaux(...)` : le son brut (PCM 24 kHz, 16 bits, mono) tel qu'ElevenLabs l'envoie, morceau par morceau ;
  - `LecteurFlux` : le joue AU FUR ET À MESURE (pw-cat en mode brut), donne le niveau pour l'orbe, se met en pause /
    reprend (barge-in, comme pw-play aujourd'hui), s'arrête net, et rend à la fin le WAV complet (cache, satellite).
Le branchement dans desktop/agent.py (`_play`) viendra quand ce fichier ne sera plus en cours de modification ailleurs.
"""
from __future__ import annotations

import array
import asyncio
import io
import json
import logging
import math
import signal
import wave
from typing import AsyncIterator, Callable
from urllib import request

logger = logging.getLogger("jarvis.voice.flux")

TAUX = 24000                 # pcm_24000 : 24 kHz, 16 bits, mono
OCTETS_PAR_S = TAUX * 2
MORCEAU = 4800               # 0,1 s de son par lecture réseau


async def morceaux(texte: str, voix: str, modele: str, cle: str, reglages: dict, langue: str | None = "fr",
                   base: str = "https://api.elevenlabs.io/v1/text-to-speech") -> AsyncIterator[bytes]:
    """Le son d'ElevenLabs en flux, morceau par morceau. Même facturation que l'appel entier (par caractère)."""
    corps = {"text": texte, "model_id": modele, "voice_settings": reglages, **({"language_code": langue} if langue else {})}
    req = request.Request(f"{base}/{voix}/stream?output_format=pcm_24000", data=json.dumps(corps).encode("utf-8"), method="POST",
                          headers={"xi-api-key": cle, "Content-Type": "application/json"})
    file: asyncio.Queue[bytes | BaseException | None] = asyncio.Queue()
    boucle = asyncio.get_running_loop()

    def lire() -> None:
        try:
            with request.urlopen(req, timeout=60) as r:
                while b := r.read(MORCEAU):
                    boucle.call_soon_threadsafe(file.put_nowait, b)
            boucle.call_soon_threadsafe(file.put_nowait, None)
        except BaseException as exc:  # noqa: BLE001 — remonté au lecteur
            boucle.call_soon_threadsafe(file.put_nowait, exc)

    boucle.run_in_executor(None, lire)
    while True:
        b = await file.get()
        if b is None:
            return
        if isinstance(b, BaseException):
            raise b
        yield b


def niveau(pcm: bytes) -> float:
    """Niveau 0..1 d'un morceau (RMS), pour l'orbe — même échelle que l'enveloppe des WAV."""
    if len(pcm) < 2:
        return 0.0
    a = array.array("h", pcm[: len(pcm) // 2 * 2])
    rms = math.sqrt(sum(x * x for x in a) / len(a)) / 32768
    return min(1.0, rms * 4)


def en_wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(TAUX)
        w.writeframes(pcm)
    return buf.getvalue()


class LecteurFlux:
    """Joue un flux PCM pendant qu'il arrive. `niveau_cb(v)` ~30 fois par seconde pour l'orbe."""

    def __init__(self, niveau_cb: Callable[[float], None] | None = None, sur_morceau: Callable[[bytes], None] | None = None,
                 commande: tuple[str, ...] = ("pw-cat", "--playback", "--raw", "--rate", str(TAUX), "--channels", "1",
                                              "--format", "s16", "--media-role", "Communication", "-")) -> None:
        self.niveau_cb = niveau_cb or (lambda v: None)
        self.sur_morceau = sur_morceau or (lambda b: None)
        self.position = 0.0                      # secondes réellement entendues (pauses comprises)
        self.commande = commande
        self.proc: asyncio.subprocess.Process | None = None
        self.en_pause = False
        self.arrete = False
        self.premier_son_s: float | None = None
        self._niveaux: list[float] = []          # un niveau par morceau reçu (0,1 s)
        self._file: asyncio.Queue[bytes | None] = asyncio.Queue()

    async def jouer(self, flux: AsyncIterator[bytes]) -> bytes:
        """Joue tout le flux (sauf arrêt) et rend le WAV complet de ce qui a été reçu.

        Le son d'ElevenLabs est lu en continu dans une file. La pause gèle pw-cat (silence immédiat) sans
        arrêter cette lecture : à la reprise, la suite de la phrase est déjà là. Avant, `stdin.drain()` bloquait
        tant que le processus était gelé, le flux mourait, et la phrase ne reprenait pas.
        """
        boucle = asyncio.get_running_loop()
        t0 = boucle.time()
        self.proc = await asyncio.create_subprocess_exec(*self.commande, stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        recu = bytearray()
        anim = asyncio.ensure_future(self._animer(boucle))
        pousser = asyncio.ensure_future(self._pousser())
        termine = False
        try:
            async for b in flux:
                if self.arrete:
                    break
                if self.premier_son_s is None:
                    self.premier_son_s = boucle.time() - t0
                recu += b
                self._niveaux.append(niveau(b))
                self.sur_morceau(b)
                if self.proc.returncode is not None:
                    self.arrete = True
                    break
                self._file.put_nowait(b)
            self._file.put_nowait(None)
            if not self.arrete:
                await pousser
                if self.proc.returncode is None and not self.arrete:
                    await self.proc.wait()
                termine = not self.arrete
        finally:
            self.arrete = True
            anim.cancel()
            if not pousser.done():
                self._file.put_nowait(None)
                pousser.cancel()
            self.niveau_cb(0.0)
            if not termine and self.proc.returncode is None:
                if self.en_pause:
                    self._signal(signal.SIGCONT)
                self.proc.kill()
                await self.proc.wait()
        return en_wav(bytes(recu))

    async def _pousser(self) -> None:
        """Écrit vers pw-cat. En pause, les morceaux restent dans la file : ElevenLabs n'attend pas."""
        assert self.proc is not None and self.proc.stdin is not None
        entree = self.proc.stdin
        try:
            while not self.arrete:
                b = await self._file.get()
                if b is None or self.arrete:
                    break
                while self.en_pause and not self.arrete:
                    await asyncio.sleep(0.02)
                if self.arrete:
                    break
                entree.write(b)
                await entree.drain()
            if not entree.is_closing():
                entree.close()
        except (BrokenPipeError, ConnectionResetError, AssertionError):
            self.arrete = True

    async def _animer(self, boucle: asyncio.AbstractEventLoop) -> None:
        """Le niveau suit ce qui est ENTENDU (position de lecture), pas ce qui est reçu (en avance)."""
        debut, pos = None, 0.0
        while True:
            await asyncio.sleep(1 / 30)
            if self.premier_son_s is None:
                continue
            if debut is None:
                debut = boucle.time()
            if self.en_pause:
                debut = boucle.time() - pos
            pos = boucle.time() - debut
            self.position = pos
            i = int(pos * 10)
            self.niveau_cb(self._niveaux[i] if i < len(self._niveaux) else 0.0)

    def _signal(self, sig: int) -> None:
        if self.proc is None or self.proc.returncode is not None:
            return
        try:
            self.proc.send_signal(sig)
        except ProcessLookupError:
            pass

    def pause(self) -> None:
        """Silence immédiat. Le flux ElevenLabs continue de remplir la file."""
        if self.proc and self.proc.returncode is None and not self.en_pause:
            self.en_pause = True
            self._signal(signal.SIGSTOP)

    def reprendre(self) -> None:
        if self.proc and self.proc.returncode is None and self.en_pause:
            self._signal(signal.SIGCONT)
            self.en_pause = False

    def arreter(self) -> None:
        """Barge-in confirmé : silence tout de suite, le reste du flux est abandonné."""
        self.arrete = True
        if self.en_pause:
            self._signal(signal.SIGCONT)
            self.en_pause = False
        if self.proc and self.proc.returncode is None:
            self.proc.kill()
        try:
            self._file.put_nowait(None)
        except asyncio.QueueFull:
            pass


__all__ = ["LecteurFlux", "en_wav", "morceaux", "niveau"]
