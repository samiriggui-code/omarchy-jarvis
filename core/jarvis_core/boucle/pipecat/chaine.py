"""Côté voix : la chaîne Pipecat de Jarvis (portée de gsms-octop voix-pc/service.py, palier 1 de l'étape 5).

    entrée → porte → [oreille] → niveaux → STT → agrégateur (VAD + fin de tour) → mesures → cerveau → TTS → niveaux
           → sortie → agrégateur de la réponse

Pipecat gère l'écoute continue, la fin de tour et les interruptions : « Jarvis… » ou « stop » pendant qu'il répond
(coupure.py), la voix s'arrête net (InterruptionFrame) et la réponse est annulée dans jarvis-core (paquet « annuler »).

Le cerveau n'est plus Octop : c'est jarvis-core, joint par sa prise (protocole.py), qui fait entrer la phrase par la
chaîne des canaux avec l'origine VOIX. Les services (STT, TTS, VAD, fin de tour) sont passés à `Voix` : le service
(service.py) donne ceux d'ElevenLabs, de Silero et de Smart Turn ; les tests et le banc donnent des doubles.
"""

from __future__ import annotations

import asyncio
import itertools
import math
import os
import time
from array import array
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    ControlFrame,
    DataFrame,
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    OutputAudioRawFrame,
    TTSSpeakFrame,
    TTSUpdateSettingsFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair, LLMUserAggregatorParams
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.llm_service import LLMService
from pipecat.services.settings import LLMSettings, TTSSettings
from pipecat.transcriptions.language import Language
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from jarvis_core.boucle import bouche, journal_voix
from jarvis_core.boucle.ecoute import retirer_reveil

from . import locuteur as loc
from . import protocole
from .coupure import DebutDeTour

EVEIL_S = 30.0  # écoute après le réveil, sans parole
ETRANGER_SCORE = float(os.environ.get("JARVIS_SPEAKER_ETRANGER", "0.2"))  # en dessous : personne du foyer
ETRANGER_S = 120.0  # un mot trop court, dit dans ce délai après une voix étrangère, est d'elle
SUITE_S = 20.0  # écoute après une réponse, pour enchaîner sans raccourci
FIN_DE_TOUR_S = 3.0  # Smart Turn : phrase jugée inachevée, close après ce silence (valeur de Pipecat)
RAPPEL_S = 2.0  # son gardé avant le réveil : « Jarvis, quelle heure est-il ? » dit d'une traite n'est pas coupé
ATTENTE_CERVEAU_S = 180.0  # une réponse du cerveau au plus (outils lents compris)
PAROLE_MAX_S = 180.0  # quelqu'un parle : la porte reste ouverte jusqu'à la fin de sa phrase, ce temps au plus
GARDE_ECHO_S = 1.0  # 19/12 : il se coupait lui-même dans la 1re seconde de sa réponse (son écho) ; personne d'autre n'y reprend
RELEVE_S = 60.0  # 19/12 : un relevé du micro par minute (des nombres, jamais de son)
SATURATION = 32000  # crête au-delà de laquelle un morceau de son est compté saturé
SOUFFLE_S = 1.5  # entre la fin du cerveau et le premier son : il répond encore
MMH = "Mm-hmm."  # dialogue : glissé dans une pause de l'autre IA, il la laisse continuer (samir, 14/12)
MMH_PAROLE_S = 4.0  # elle parle depuis au moins ce temps
MMH_ECART_S = 15.0  # entre deux : plus souvent, ça devient un tic
MMH_ATTENTE_S = 0.2  # le temps que Smart Turn dise si la phrase est finie
MMH_SUITE_S = 3.0  # après un « mm-hmm », silence laissé à l'autre pour reprendre
EXCUSE = "Une erreur est survenue."  # la réplique error_generic de la banque (dialogues/quotidien.yaml)


@dataclass
class PhraseTapee(DataFrame):
    """Une phrase tapée (orbe, commande « say ») : même chemin qu'une phrase dite, sans juger le locuteur."""

    texte: str = ""


@dataclass
class ChoixTimbre(ControlFrame):
    """Avec quelle voix dire ce qui suit (protocole.timbre_du_paquet) : envoyé devant chaque phrase."""

    timbre: dict[str, str] = field(default_factory=dict)


def niveau_audio(pcm: bytes) -> float:
    """Niveau d'un morceau de son PCM 16 bits, de 0 à 1 (assez pour animer l'orbe)."""
    echantillons = array("h", pcm[: len(pcm) - len(pcm) % 2])[::4]
    if not echantillons:
        return 0.0
    rms = math.sqrt(sum(x * x for x in echantillons) / len(echantillons)) / 32768
    return min(1.0, rms * 4)


class ReleveMicro:
    """Le micro minute par minute, sans rien garder du son : combien de secondes reçues pour combien de secondes
    passées (un écart = des trous dans le flux), niveau moyen et crête (0 à 1), morceaux saturés."""

    def __init__(self, horloge: Any = time.monotonic) -> None:
        self._horloge = horloge
        self._raz()

    def _raz(self) -> None:
        self._debut = self._horloge()
        self._audio_s = 0.0
        self._carres = 0.0
        self._n = 0
        self._pic = 0
        self._sature = 0

    def ajouter(self, pcm: bytes, taux: int) -> dict[str, Any] | None:
        """Compte un morceau de son ; rend le relevé quand la minute est passée, sinon None."""
        n = len(pcm) // 2
        if n and taux:
            e = array("h", pcm[: n * 2])
            self._audio_s += n / taux
            pic = max(max(e), -min(e))
            self._pic = max(self._pic, pic)
            self._sature += pic >= SATURATION
            sous = e[::4]
            self._carres += sum(x * x for x in sous)
            self._n += len(sous)
        mur = self._horloge() - self._debut
        if mur < RELEVE_S:
            return None
        releve = {
            "audio_s": round(self._audio_s, 1),
            "mur_s": round(mur, 1),
            "rms": round(math.sqrt(self._carres / self._n) / 32768, 4) if self._n else 0.0,
            "pic": round(self._pic / 32768, 3),
            "sature": self._sature,
        }
        self._raz()
        return releve


def derniere_phrase(messages: list[Any]) -> str:
    """Le texte du dernier message de samir (jarvis-core garde lui-même l'historique)."""
    for m in reversed(messages):
        role = m.get("role") if isinstance(m, dict) else getattr(m, "role", None)
        if role != "user":
            continue
        contenu = m.get("content") if isinstance(m, dict) else getattr(m, "content", "")
        if isinstance(contenu, list):
            contenu = " ".join(p.get("text", "") for p in contenu if isinstance(p, dict))
        return str(contenu or "").strip()
    return ""


# ── la prise vers jarvis-core ────────────────────────────────────────────────────────────────────────────────────────
class Lien:
    """Le client de la prise de jarvis-core : envoie les phrases, range les réponses par tour, relaie le reste."""

    def __init__(self, voix: Voix, chemin: Path | None = None) -> None:
        self.voix = voix
        self.chemin = chemin or protocole.chemin_prise()
        self._ecrivain: asyncio.StreamWriter | None = None
        self._lecteur: asyncio.Task[None] | None = None
        self._ids = itertools.count(1)
        self.tour: int | None = None
        self.reponse: asyncio.Queue[dict[str, Any]] | None = None

    async def _connecter(self) -> None:
        lecteur, self._ecrivain = await asyncio.open_unix_connection(str(self.chemin), limit=protocole.LIGNE_MAX)
        self._lecteur = asyncio.create_task(self._lire(lecteur), name="voix-pipecat-lien")
        journal_voix.log("pipecat_lien")

    async def _lire(self, lecteur: asyncio.StreamReader) -> None:
        try:
            while ligne := await lecteur.readline():
                if (paquet := protocole.decoder(ligne)) is not None:
                    await self._recu(paquet)
        except ConnectionError:
            pass  # jarvis-core redémarre : garder_relie() renoue
        finally:
            self._ecrivain = None
            if self.reponse is not None:
                await self.reponse.put({"type": "coupure", "id": self.tour})

    async def _recu(self, paquet: dict[str, Any]) -> None:
        genre = paquet["type"]
        if genre in ("mot", "fin", "erreur", "refus"):
            if genre == "fin":
                self.voix.regler_dialogue(paquet.get("dialogue"))
            if self.reponse is not None and paquet.get("id") == self.tour:
                await self.reponse.put(paquet)  # une réponse d'un tour annulé arrive trop tard : ignorée
        elif genre == "annonce" and paquet.get("texte"):
            await self.voix.annoncer(str(paquet["texte"]), protocole.timbre_du_paquet(paquet.get("timbre")))
        elif genre == "ecouter":
            self.voix.regler_dialogue(paquet.get("dialogue"))
            await self.voix.ecouter(str(paquet.get("par") or "orbe"))
        elif genre == "stop":
            await self.voix.interrompre("orbe")

    @property
    def relie(self) -> bool:
        return self._ecrivain is not None and not self._ecrivain.is_closing()

    async def garder_relie(self) -> bool:
        """Se relie à la prise de jarvis-core si ce n'est pas fait (au démarrage, puis après un redémarrage du Core) :
        sans ce lien, le clic sur l'orbe (« ecouter ») et les annonces du Core n'arrivent pas jusqu'à la voix."""
        if self.relie:
            return True
        try:
            await self._connecter()
        except OSError:
            return False
        return True

    async def envoyer(self, paquet: dict[str, Any]) -> None:
        if self._ecrivain is None:
            await self._connecter()
        assert self._ecrivain is not None
        self._ecrivain.write(protocole.encoder(paquet))
        await self._ecrivain.drain()

    async def signaler(self, paquet: dict[str, Any]) -> None:
        """État ou niveau pour l'orbe : jamais bloquant, perdu si jarvis-core n'est pas là."""
        if self._ecrivain is None:
            return
        try:
            self._ecrivain.write(protocole.encoder(paquet))
        except (ConnectionError, RuntimeError):
            self._ecrivain = None

    def ouvrir_tour(self) -> int:
        self.tour = next(self._ids)
        self.reponse = asyncio.Queue()
        return self.tour

    def fermer_tour(self) -> None:
        self.tour, self.reponse = None, None

    async def annuler(self) -> None:
        if self._ecrivain is None:
            return
        try:
            await self.envoyer({"type": "annuler"})
            journal_voix.log("pipecat_annulation")
        except (ConnectionError, RuntimeError):
            self._ecrivain = None

    async def fermer(self) -> None:
        if self._lecteur is not None:
            self._lecteur.cancel()
        if self._ecrivain is not None:
            self._ecrivain.close()
            self._ecrivain = None


# ── les maillons ─────────────────────────────────────────────────────────────────────────────────────────────────────
class Niveaux(FrameProcessor):
    """Niveau sonore pour l'orbe : le micro pendant l'écoute, la voix de Jarvis pendant qu'il parle (30 fois/s)."""

    def __init__(self, voix: Voix) -> None:
        super().__init__()
        self.voix = voix
        self.dernier = 0.0

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        sa_voix = isinstance(frame, OutputAudioRawFrame) and direction == FrameDirection.DOWNSTREAM
        if sa_voix or isinstance(frame, InputAudioRawFrame):
            maintenant = time.monotonic()
            # pendant qu'il parle, l'orbe suit sa voix ; celle de samir s'y ajoute si elle est plus forte
            if maintenant - self.dernier >= 1 / 30 and (sa_voix or self.voix.porte.eveille):
                self.dernier = maintenant
                v = niveau_audio(frame.audio)
                if sa_voix:
                    self.voix.niveau_voix = v
                elif self.voix.porte.parle and v <= self.voix.niveau_voix:
                    v = -1.0
                if v >= 0:
                    await self.voix.lien.signaler({"type": "niveau", "v": round(v, 3)})
        await self.push_frame(frame, direction)


class Bouche(FrameProcessor):
    """Après la sortie : la forme de la bouche au moment où le son se joue vraiment, pour le visage de l'interface (boucle/bouche.py)."""

    def __init__(self, voix: Voix) -> None:
        super().__init__()
        self.voix = voix
        self.fort = 0.05
        self.ouverte = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, OutputAudioRawFrame) and direction == FrameDirection.DOWNSTREAM:
            x = np.frombuffer(frame.audio[: len(frame.audio) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
            niveau = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
            self.fort = max(niveau, self.fort * 0.998, 0.02)      # une voix douce ouvre la bouche autant qu'une voix forte
            f = bouche.forme(x, frame.sample_rate, self.fort * 0.8)
            if any(f) or self.ouverte:
                self.ouverte = any(f)
                await self.voix.lien.signaler({"type": "bouche", "f": list(f)})
        await self.push_frame(frame, direction)


class Porte(FrameProcessor):
    """Ne laisse passer le micro que lorsque Jarvis est éveillé (son nom, raccourci ou orbe, puis fenêtre de suite)."""

    def __init__(self, voix: Voix) -> None:
        super().__init__()
        self.voix = voix
        self.jusqua = 0.0
        self.parle = False
        self.coupee = False  # sa phrase a été interrompue : jarvis-core le sait (un brief se met en pause)
        self.parle_debut = 0.0  # quand Jarvis a commencé à parler (garde contre son propre écho)
        self.parole_jusqua = 0.0  # quelqu'un est en train de parler
        self.avant_parole: float | None = None  # la fin de l'écoute telle qu'elle était avant cette parole
        self._rappel: deque[InputAudioRawFrame] = deque()
        self._rappel_s = 0.0
        self.releve = ReleveMicro()

    def eveiller(self, duree: float = EVEIL_S) -> None:
        self.jusqua = max(self.jusqua, time.monotonic() + duree)

    def endormir(self) -> None:
        self.jusqua = 0.0

    def oublier_parole(self) -> None:
        """La parole entendue n'était pas pour lui : elle ne prolonge pas l'écoute (la télé gardait le micro ouvert)."""
        if self.avant_parole is not None:
            self.jusqua = min(self.jusqua, self.avant_parole)
        self.avant_parole = None

    @property
    def eveille(self) -> bool:
        return self.parle or time.monotonic() < max(self.jusqua, self.parole_jusqua)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame) and (releve := self.releve.ajouter(frame.audio, frame.sample_rate)):
            reveil = self.voix.reveil
            quasi = getattr(reveil, "quasi", 0)
            if reveil is not None:
                reveil.quasi = 0
            journal_voix.log("pipecat_micro", quasi_reveils=quasi, **releve)
        if self.voix.dialogue_jusqua and time.monotonic() > self.voix.dialogue_jusqua:
            self.voix.regler_dialogue(None)  # le face-à-face s'est éteint sans le dire
        if isinstance(frame, InputAudioRawFrame) and not self.eveille:
            await self._guetter(frame, direction)
            return  # Jarvis dort : rien ne part
        if isinstance(frame, BotStartedSpeakingFrame):
            self.parle, self.coupee = True, False
            self.parle_debut = time.monotonic()
            await self.voix.signaler("speaking")
        elif isinstance(frame, BotStoppedSpeakingFrame):
            self.parle, self.avant_parole = False, None
            self.voix.souffle = 0.0  # il a fini de parler : la phrase qui suit aussitôt est pour lui
            if not self.voix.media_en_cours:
                self.eveiller(self.voix.suite_s)  # fenêtre de suite après sa réponse
            await self.voix.signaler("listening")
        await self.push_frame(frame, direction)

    async def _guetter(self, frame: InputAudioRawFrame, direction: FrameDirection) -> None:
        """Jarvis dort : le son reste ici, on y cherche son nom ; trouvé, les dernières secondes partent avec la suite."""
        reveil = self.voix.reveil
        if reveil is None:
            return
        self._rappel.append(frame)
        self._rappel_s += len(frame.audio) / 2 / frame.sample_rate
        while self._rappel_s > RAPPEL_S:
            self._rappel_s -= len(self._rappel[0].audio) / 2 / self._rappel.popleft().sample_rate
        entendu = await asyncio.to_thread(reveil.entendre, frame.audio)
        if not entendu and not self.eveille:
            return
        if entendu:
            await self.voix.ecouter("nom")
        else:  # réveillé entre-temps par le raccourci ou l'orbe
            reveil.raz()
        garde, self._rappel, self._rappel_s = list(self._rappel), deque(), 0.0
        for f in garde if entendu else garde[-1:]:
            await self.push_frame(f, direction)


class Oreille(FrameProcessor):
    """Garde le son de l'énoncé en cours pour reconnaître le locuteur (seulement si la fonction est active)."""

    def __init__(self, voix: Voix) -> None:
        super().__init__()
        self.voix = voix

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self.voix.enonce.ajouter(frame.audio)
        elif isinstance(frame, UserStartedSpeakingFrame):  # diffusé aussi vers l'amont par l'agrégateur
            self.voix.enonce.debut()
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self.voix.enonce.fin()
        await self.push_frame(frame, direction)


class Instruments(FrameProcessor):
    """Mesure fin de parole → premier son, et compte les interruptions (journal de la voix, voix.jsonl)."""

    def __init__(self, voix: Voix) -> None:
        super().__init__()
        self.voix = voix
        self.fin_parole: float | None = None
        self._pause: asyncio.Task[None] | None = None

    async def _approuver(self) -> None:
        """Une pause au milieu de sa phrase : « Mm-hmm », sans prendre la parole ni passer par le cerveau."""
        await asyncio.sleep(MMH_ATTENTE_S)
        if self.voix.peut_approuver():
            self.voix.approuve()
            journal_voix.log("pipecat_mmh")
            await self.push_frame(TTSSpeakFrame(MMH, append_to_context=False))

    async def _finir_pause(self) -> None:
        if self._pause is not None and not self._pause.done():
            await self.cancel_task(self._pause)
        self._pause = None

    async def cleanup(self) -> None:
        await self._finir_pause()
        await super().cleanup()

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, VADUserStartedSpeakingFrame | UserStoppedSpeakingFrame):
            await self._finir_pause()
            self.voix.fin_approbation()
        elif isinstance(frame, VADUserStoppedSpeakingFrame) and self.voix.dialogue_jusqua:
            await self._finir_pause()
            self._pause = self.create_task(self._approuver())
        if isinstance(frame, UserStartedSpeakingFrame):
            self.voix.parle_depuis = time.monotonic()
            if self.voix.porte.avant_parole is None:
                self.voix.porte.avant_parole = self.voix.porte.jusqua
            self.voix.porte.eveiller(EVEIL_S)
            self.voix.porte.parole_jusqua = time.monotonic() + PAROLE_MAX_S
            await self.voix.signaler("listening")
        elif isinstance(frame, UserStoppedSpeakingFrame):
            self.fin_parole = time.monotonic()
            self.voix.parle_depuis = 0.0
            self.voix.porte.parole_jusqua = 0.0
            self.voix.porte.eveiller(EVEIL_S)
            journal_voix.log("pipecat_fin_parole")
            await self.voix.signaler("thinking")
        elif isinstance(frame, BotStartedSpeakingFrame) and self.fin_parole is not None:
            latence = round(time.monotonic() - self.fin_parole, 3)
            self.voix.latences.append(latence)
            journal_voix.log("pipecat_premier_son", latence_s=latence)
            self.fin_parole = None
        elif isinstance(frame, InterruptionFrame):
            self.voix.interruptions += 1
            if self.voix.porte.parle:  # samir parle pendant que Jarvis parle : une vraie coupure de parole
                self.voix.coupures += 1
                self.voix.porte.coupee = True
            journal_voix.log("pipecat_interruption", coupure=self.voix.porte.parle)
        await self.push_frame(frame, direction)


class CerveauJarvis(LLMService):
    """Le cerveau, c'est jarvis-core, joint par sa prise : la phrase part, la réponse revient phrase par phrase."""

    def __init__(self, voix: Voix) -> None:
        super().__init__(
            settings=LLMSettings(
                model="jarvis-core",
                system_instruction=None,
                temperature=None,
                max_tokens=None,
                top_p=None,
                top_k=None,
                frequency_penalty=None,
                presence_penalty=None,
                seed=None,
                filter_incomplete_user_turns=None,
                user_turn_completion_config=None,
            )
        )
        self.voix = voix

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, PhraseTapee):
            texte, dite, nomme = frame.texte.strip(), False, True
        elif isinstance(frame, LLMContextFrame):
            texte, dite = derniere_phrase(frame.context.get_messages()), True
            texte, nomme = retirer_reveil(texte)
            if nomme and not texte:  # « Jarvis » seul : il répond « Oui ? » et reste à l'écoute de la demande
                self.voix.porte.eveiller(EVEIL_S)
                await self.voix.signaler("listening")
                self.voix.acquiesce = True
                self.voix.convier()
                oui = "Yes?" if self.voix.timbre.actuel[1] == "en" else "Oui ?"
                await self.push_frame(TTSSpeakFrame(oui, append_to_context=False))
                return
        else:
            await self.push_frame(frame, direction)
            return
        if texte:
            self.voix.en_tour, self.voix.acquiesce = True, False
            try:
                await self._tour(texte, dite, nomme)
            finally:
                self.voix.en_tour = self.voix.recherche = False

    async def _verdict(self) -> dict[str, Any] | None:
        """Qui a parlé (fonction active seulement) : le verdict voyage avec la phrase, jamais l'empreinte."""
        ident = self.voix.identifiant
        if ident is None:
            return None
        verdict = await asyncio.to_thread(loc.juger, ident, self.voix.enonce.prendre())
        journal_voix.log("pipecat_locuteur", statut=verdict.status, score=round(float(verdict.score), 2))
        return protocole.locuteur_en_paquet(verdict)

    async def _tour(self, texte: str, dite: bool, nomme: bool = False) -> None:
        voix, lien = self.voix, self.voix.lien
        if voix.dialogue_jusqua and dite:  # l'autre IA a repris avant la réponse : le début et la suite partent ensemble
            texte = f"{voix.sans_reponse} {texte}".strip()
            voix.sans_reponse = texte
        paquet: dict[str, Any] = {"type": "phrase", "texte": texte}
        if not dite:
            paquet["tapee"] = True  # écrite par samir : jamais prise pour la voix d'une autre IA
        if dite and (verdict := await self._verdict()) is not None:
            if verdict["status"] in ("jarvis", "ia"):
                return  # sa propre voix (écho) ou une autre IA : rien ne part
            if voix.pas_pour_lui(verdict, nomme):  # la télé, une conversation à côté : ni réponse, ni écoute prolongée
                voix.porte.oublier_parole()
                journal_voix.log("pipecat_pas_pour_lui", statut=verdict["status"], score=verdict["score"])
                await voix.signaler("listening" if voix.porte.eveille else "idle")
                return
            paquet["locuteur"] = verdict
        voix.porte.avant_parole = None
        voix.phrases.append(texte)
        await voix.signaler("thinking")
        await self.push_frame(LLMFullResponseStartFrame())
        t0, premier = time.monotonic(), True
        paquet["id"] = lien.ouvrir_tour()
        try:
            await lien.envoyer(paquet)
            while True:
                recu = await asyncio.wait_for(lien.reponse.get(), ATTENTE_CERVEAU_S)  # type: ignore[union-attr]
                if recu["type"] == "mot" and recu.get("texte"):
                    if premier:
                        voix.premiers_mots.append(round(time.monotonic() - t0, 3))
                        journal_voix.log("pipecat_premier_mot", latence_s=voix.premiers_mots[-1])
                        premier = False
                    voix.sans_reponse, voix.recherche = "", False
                    voix.reponses.append(str(recu["texte"]))
                    voix.noter_dit(str(recu["texte"]))
                    await self.push_frame(ChoixTimbre(timbre=protocole.timbre_du_paquet(recu.get("timbre"))))
                    await self._push_llm_text(str(recu["texte"]) + " ")
                elif recu["type"] == "erreur":
                    journal_voix.log("pipecat_erreur_cerveau", type="erreur")
                    await self._push_llm_text(EXCUSE)
                    break
                elif recu["type"] == "coupure":
                    raise ConnectionError("prise de jarvis-core fermée")
                elif recu["type"] in ("fin", "refus"):
                    break
        except asyncio.CancelledError:
            await lien.annuler()  # samir a coupé la parole : la réponse s'arrête aussi dans jarvis-core
            raise
        except (OSError, TimeoutError) as exc:
            journal_voix.log("pipecat_erreur_cerveau", type=type(exc).__name__)
            await self._push_llm_text(EXCUSE)
        else:
            if not premier:
                voix.souffle = time.monotonic() + SOUFFLE_S
        finally:
            lien.fermer_tour()
            await self.push_frame(LLMFullResponseEndFrame())


class Timbre(FrameProcessor):
    """Juste avant la synthèse : donne à chaque phrase la voix du persona qui la dit, ou celle de Jarvis.

    Placé dans le flux, après le cerveau : le changement garde l'ordre des phrases. Au milieu d'une réponse, la partie
    déjà dite est close avant le changement (Pipecat finit de la jouer), puis la suite repart avec la nouvelle voix."""

    def __init__(self, voix_de_jarvis: str) -> None:
        super().__init__()
        self.voix_de_jarvis = voix_de_jarvis
        self.actuel = (voix_de_jarvis, "fr")
        self._en_reponse = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, ChoixTimbre):
            await self._choisir(frame.timbre)
            return
        if isinstance(frame, LLMFullResponseStartFrame):
            self._en_reponse = True
        elif isinstance(frame, LLMFullResponseEndFrame | InterruptionFrame):
            self._en_reponse = False
        await self.push_frame(frame, direction)

    async def _choisir(self, timbre: dict[str, str]) -> None:
        voulu = (timbre["voix"] or self.voix_de_jarvis, timbre["langue"])
        change = voulu != self.actuel
        journal_voix.log(
            "pipecat_voix", qui=timbre["qui"], voix=voulu[0][:6], langue=voulu[1], change=change
        )  # de quoi contrôler : qui parle, et le début de l'identifiant de sa voix
        if not change:
            return
        if self._en_reponse:
            await self.push_frame(LLMFullResponseEndFrame())
        langue = Language.EN if voulu[1] == "en" else Language.FR
        await self.push_frame(TTSUpdateSettingsFrame(delta=TTSSettings(voice=voulu[0], language=langue)))
        self.actuel = voulu
        if self._en_reponse:
            await self.push_frame(LLMFullResponseStartFrame())


# ── la chaîne assemblée ──────────────────────────────────────────────────────────────────────────────────────────────
class Voix:
    """La chaîne vocale assemblée : ses maillons et son état, pour le service, le banc et les tests."""

    def __init__(
        self,
        entree: Any,
        sortie: Any,
        *,
        stt: Any,
        tts: Any,
        vad: Any,
        strategies: Any = None,
        chemin_prise: Path | None = None,
        identifiant: Any = None,
        reveil: Any = None,
        fin_de_tour: Any = None,
        voix_de_jarvis: str = "",
    ) -> None:
        self.tache: Any = None  # la PipelineTask (annonces, phrases tapées, interruptions)
        self.etat_courant = "idle"
        self.media_en_cours = False
        self.niveau_voix = 0.0  # le niveau de sa propre voix, à l'instant où elle sort
        self.identifiant = identifiant  # qui parle (locuteur.charger()), None : fonction inactive
        self.reveil = reveil  # son nom, écouté quand il dort (reveil.charger()), None : raccourci et orbe seulement
        self.enonce = loc.Enonce()
        self.latences: list[float] = []  # fin de parole → premier son de Jarvis
        self.premiers_mots: list[float] = []  # phrase envoyée → premier mot du cerveau
        self.interruptions = 0  # chaque début de parole de samir interrompt (Pipecat)
        self.coupures = 0  # dont pendant que Jarvis parlait
        self.phrases: list[str] = []
        self.reponses: list[str] = []
        self.en_tour = False  # une phrase est chez le cerveau
        self.acquiesce = False  # il dit « Oui ? » : la demande qui suit ne doit pas attendre qu'il ait fini
        self.convie_jusqua = 0.0  # on vient de l'appeler : la phrase qui suit est pour lui, même d'une voix inconnue
        self.etranger_le = 0.0  # dernière voix étrangère au foyer entendue (0 : la dernière voix jugée était du foyer)
        self.souffle = 0.0
        self.suite_s = SUITE_S  # plus longue pendant un dialogue avec une autre IA (regler_dialogue)
        self.dialogue_jusqua = 0.0  # 0 : pas de dialogue en cours
        self.sans_reponse = ""  # dialogue : ce que l'autre IA a dit et qui n'a pas encore reçu un mot de réponse
        self.vad = vad
        self.fin_de_tour = fin_de_tour  # Smart Turn : son silence maximal est raccourci en dialogue
        self.recherche = False  # dialogue : il a prévenu qu'il cherche, une relance n'annule pas son travail
        self.parle_depuis = 0.0  # début du tour de l'autre, 0 : personne ne parle
        self._mmh_le = 0.0  # dernier « mm-hmm »
        self._fin_dialogue_s = FIN_DE_TOUR_S
        self._silence_normal = getattr(getattr(vad, "params", None), "stop_secs", None)
        self._dit: deque[str] = deque(maxlen=8)
        self.lien = Lien(self, chemin_prise)
        self.porte = Porte(self)
        self.cerveau = CerveauJarvis(self)
        self.timbre = Timbre(voix_de_jarvis)
        strategies = strategies or UserTurnStrategies()
        strategies.start = [DebutDeTour(self.repond, lambda: " ".join(self._dit), reprend=self.reprend)]
        params = LLMUserAggregatorParams(vad_analyzer=vad, user_turn_strategies=strategies)
        agregats = LLMContextAggregatorPair(LLMContext(), user_params=params)
        oreille = [Oreille(self)] if identifiant is not None else []
        self.pipeline = Pipeline(
            [
                entree,
                self.porte,
                *oreille,
                Niveaux(self),
                stt,
                agregats.user(),
                Instruments(self),
                self.cerveau,
                self.timbre,
                tts,
                sortie,
                Niveaux(self),
                Bouche(self),
                agregats.assistant(),
            ]
        )

    async def signaler(self, etat: str) -> None:
        """État de Jarvis pour l'orbe et l'interface (servies par jarvis-core) : idle, listening, thinking, speaking."""
        coupe = self.etat_courant == "speaking" and etat != "speaking" and (self.porte.parle or self.porte.coupee)
        self.etat_courant = etat
        await self.lien.signaler({"type": "etat", "etat": etat} | ({"coupe": True} if coupe else {}))

    def repond(self) -> bool:
        """Il réfléchit ou il parle : seuls son nom ou « stop » le coupent (coupure.py)."""
        return self.en_tour or (self.porte.parle and not self.acquiesce) or time.monotonic() < self.souffle

    def convier(self) -> None:
        self.convie_jusqua = time.monotonic() + EVEIL_S

    def pas_pour_lui(self, verdict: dict[str, Any], nomme: bool) -> bool:
        """Une voix étrangère au foyer, qui ne dit pas « Jarvis », juste parce que l'écoute était encore ouverte.

        Le 22/12, la télé a tenu la conversation des heures : 336 phrases d'une voix inconnue, chaque réponse rouvrant
        l'écoute. Les voix de la télé notent moins de 0,18 contre les profils du foyer ; celle de samir, mal reconnue,
        plus de 0,4. Entre les deux, on répond. Une personne non enregistrée dit « Jarvis » à chaque demande. Un mot trop
        court pour être jugé suit la voix d'avant. Sans objet en dialogue avec une autre IA."""
        maintenant, statut = time.monotonic(), verdict["status"]
        if statut in ("connu", "ambigu") or (statut == "inconnu" and verdict["score"] >= ETRANGER_SCORE):
            self.etranger_le = 0.0
            return False
        if statut == "inconnu":
            self.etranger_le = maintenant
        elif statut != "trop_court" or not self.etranger_le or maintenant - self.etranger_le > ETRANGER_S:
            return False
        if nomme or self.dialogue_jusqua or maintenant < self.convie_jusqua:
            self.convie_jusqua = 0.0
            return False
        return True

    def reprend(self) -> bool:
        """Peut-on lui prendre la parole maintenant ? Oui pendant qu'il parle : il se tait dès qu'on intervient (14/12,
        samir). Pendant qu'il réfléchit, non : une conversation autour de lui annulait ses réponses (13/12) ; sauf en
        dialogue, où l'autre IA finit sa phrase. Jamais pendant qu'un outil cherche la réponse de ce dialogue."""
        if self.recherche:
            return False
        if self.porte.parle and time.monotonic() - self.porte.parle_debut < GARDE_ECHO_S:
            return False  # sa 1re seconde : ce qu'on entend est son écho ; son nom et « stop » coupent toujours
        return self.porte.parle or bool(self.dialogue_jusqua and self.sans_reponse)

    def peut_approuver(self) -> bool:
        """Le moment d'un « mm-hmm » : dialogue, elle parle depuis un moment, et Smart Turn juge la phrase inachevée."""
        maintenant = time.monotonic()
        return (
            maintenant < self.dialogue_jusqua
            and self.parle_depuis > 0
            and maintenant - self.parle_depuis >= MMH_PAROLE_S
            and maintenant - self._mmh_le >= MMH_ECART_S
            and not (self.en_tour or self.porte.parle)
            and self.fin_de_tour is not None
            and bool(self.fin_de_tour.speech_triggered)
        )

    def approuve(self) -> None:
        self._mmh_le = time.monotonic()
        self.acquiesce = True  # comme « Oui ? » : ce qu'elle dit par-dessus est gardé, ce n'est pas une coupure
        self.fin_de_tour._stop_ms = MMH_SUITE_S * 1000

    def fin_approbation(self) -> None:
        if self.fin_de_tour is not None and self.dialogue_jusqua:
            self.fin_de_tour._stop_ms = self._fin_dialogue_s * 1000

    def noter_dit(self, texte: str) -> None:
        self._dit.append(texte)

    def occupe(self) -> bool:
        return self.etat_courant in ("thinking", "speaking")

    async def interrompre(self, par: str) -> None:
        """Coupe Jarvis net (orbe, commande « stop ») : la réponse en cours est aussi annulée dans jarvis-core."""
        if self.tache is not None:
            await self.tache.queue_frames([InterruptionFrame()])
        await self.lien.annuler()
        self.souffle = 0.0
        self.porte.endormir()
        journal_voix.log("pipecat_stop", par=par)
        await self.signaler("idle")

    def regler_dialogue(self, reglage: Any) -> None:
        """L'écoute d'un face-à-face avec une autre IA (paquet « fin ») ; None : celle de tous les jours.

        L'autre IA marque des pauses au milieu de ses phrases : il faut un vrai silence avant de lui répondre, et plus de
        temps pour qu'elle commence. Sans nouvelle du Core pendant `repos` secondes, tout revient à la normale."""
        if isinstance(reglage, dict):
            self.suite_s = max(SUITE_S, min(300.0, float(reglage.get("suite") or SUITE_S)))
            self.dialogue_jusqua = time.monotonic() + max(10.0, float(reglage.get("repos") or 150.0))
            self._fin_dialogue_s = max(0.6, min(5.0, float(reglage.get("silence") or 1.5)))
            self._regler_silence(0.6, self._fin_dialogue_s)
        elif self.dialogue_jusqua:
            self.suite_s, self.dialogue_jusqua, self.sans_reponse = SUITE_S, 0.0, ""
            self._regler_silence(self._silence_normal, FIN_DE_TOUR_S)
            self.porte.jusqua = min(self.porte.jusqua, time.monotonic() + SUITE_S)

    def _regler_silence(self, s: float | None, fin_s: float) -> None:
        """`s` : la pause qui fait juger la phrase finie ou non ; `fin_s` : le silence qui la clôt dans tous les cas."""
        if self.fin_de_tour is not None:
            self.fin_de_tour.params.stop_secs = fin_s
            self.fin_de_tour._stop_ms = fin_s * 1000  # Pipecat ne relit pas ses paramètres en marche
        params = getattr(self.vad, "params", None)
        if params is None or s is None or params.stop_secs == s:
            return
        self.vad.set_params(params.model_copy(update={"stop_secs": s}))
        journal_voix.log("pipecat_silence", s=s)

    async def ecouter(self, par: str) -> None:
        self.porte.eveiller(max(EVEIL_S, self.suite_s))
        self.porte.avant_parole = None
        self.convier()
        journal_voix.log("pipecat_reveil", par=par)
        await self.signaler("listening")

    async def dire_tape(self, texte: str) -> None:
        if self.occupe():
            await self.interrompre("clavier")
        if self.tache is not None and texte.strip():
            await self.tache.queue_frames([PhraseTapee(texte=texte.strip())])

    async def annoncer(self, texte: str, timbre: dict[str, str] | None = None) -> None:
        """Jarvis prend la parole de lui-même : dit tel quel, interruptible."""
        if self.tache is not None and texte.strip():
            self.acquiesce = False
            self.recherche = bool(self.en_tour and self.dialogue_jusqua)
            self.sans_reponse = ""  # il a pris la parole : la recherche en cours n'est plus annulée par une relance
            self.noter_dit(texte.strip())
            choix = ChoixTimbre(timbre=timbre or protocole.timbre_du_paquet(None))
            await self.tache.queue_frames([choix, TTSSpeakFrame(texte.strip())])
