"""Banc de mesure de la voix Pipecat (outil de développement) : latence et coupure, sur des fichiers audio, sans service.

Porté de gsms-octop voix-pc (essai.py pour la latence et la coupure, evaluer.py pour le mot de réveil), sans micro ni
enceintes ni appel extérieur : une fausse carte son lit des phrases (WAV 16 kHz mono 16 bits, ou des sons synthétiques)
au rythme réel à la place du micro, et enregistre la voix de Jarvis dans un fichier. STT, TTS et cerveau sont simulés ;
la chaîne, elle, est la vraie (chaine.Voix) et passe par la vraie prise (prise.PriseVoix).

On mesure, comme l'essai d'Octop :
  1. une question simple : fin de la phrase → premier son de Jarvis, et phrase envoyée → premier mot du cerveau ;
  2. une coupure : une question à réponse longue, puis « stop » pendant qu'il parle : interruption vue, et réponse
     annulée côté cerveau.

    python -m jarvis_core.boucle.pipecat.banc                       # sons synthétiques, VAD à l'énergie
    python -m jarvis_core.boucle.pipecat.banc --question q.wav --longue l.wav --stop s.wav --vad silero
    python -m jarvis_core.boucle.pipecat.banc reveil --banc <dossier> [--modele hey_jarvis]   (openWakeWord installé)

Tourne dans l'environnement de la voix (Pipecat). Rien n'est écrit hors du dossier --sortie (défaut : aucun fichier).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
import time
import wave
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipecat.audio.vad.vad_analyzer import VADAnalyzer, VADParams
from pipecat.frames.frames import Frame, InputAudioRawFrame, OutputAudioRawFrame, StartFrame, TranscriptionFrame
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.services.settings import STTSettings, TTSSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.services.tts_service import TTSService
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies

from .chaine import Voix
from .prise import PriseVoix

TAUX = 16000
PAS = 640  # 20 ms à 16 kHz, 16 bits
SECONDES_PAR_CARACTERE = 0.03  # durée de la voix simulée


# ── sons ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def parole_synthetique(duree_s: float, graine: int = 1) -> bytes:
    """Un son qui « parle » pour un VAD à l'énergie : un bruit modulé en syllabes (4 par seconde)."""
    alea = random.Random(graine)
    n = int(TAUX * duree_s)
    ech = (int(9000 * abs(math.sin(math.pi * 4 * i / TAUX)) * (alea.random() * 2 - 1)) for i in range(n))
    return b"".join(int(x).to_bytes(2, "little", signed=True) for x in ech)


def silence(duree_s: float) -> bytes:
    return b"\0" * (int(TAUX * duree_s) * 2)


def lire_wav(chemin: Path) -> bytes:
    with wave.open(str(chemin), "rb") as w:
        if w.getframerate() != TAUX or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(f"{chemin} : il faut du WAV 16 kHz mono 16 bits")
        return w.readframes(w.getnframes())


def ecrire_wav(chemin: Path, pcm: bytes, taux: int) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(chemin), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(taux)
        w.writeframes(pcm)


# ── services simulés ─────────────────────────────────────────────────────────────────────────────────────────────────
class VadEnergie(VADAnalyzer):
    """Un VAD au volume seul, pour les sons synthétiques (Silero ne reconnaît pas un bruit comme une voix)."""

    def num_frames_required(self) -> int:
        return 512

    def voice_confidence(self, buffer: bytes) -> float:
        n = len(buffer) // 2
        if not n:
            return 0.0
        rms = math.sqrt(
            sum(int.from_bytes(buffer[i : i + 2], "little", signed=True) ** 2 for i in range(0, 2 * n, 2)) / n
        )
        return min(1.0, rms / 2000)


class SttSimule(SegmentedSTTService):
    """Rend, dans l'ordre, les transcriptions prévues (une par énoncé)."""

    def __init__(self, textes: list[str]) -> None:
        super().__init__(settings=STTSettings(model=None, language=None), trailing_silence_secs=0)
        self.textes = list(textes)

    async def run_stt(self, audio: bytes) -> AsyncIterator[Frame]:
        texte = self.textes.pop(0) if self.textes else ""
        if texte:
            yield TranscriptionFrame(texte, "samir", datetime.now(UTC).isoformat())


class TtsSimule(TTSService):
    """Une voix simulée : un son dont la durée suit la longueur du texte (16 kHz)."""

    def __init__(self) -> None:
        super().__init__(
            push_start_frame=True, push_stop_frames=True, settings=TTSSettings(model=None, voice=None, language=None)
        )

    async def run_tts(self, text: str, context_id: str) -> AsyncIterator[Frame]:
        pcm = parole_synthetique(max(0.2, len(text) * SECONDES_PAR_CARACTERE), graine=len(text))

        async def morceaux() -> AsyncIterator[bytes]:
            for i in range(0, len(pcm), 3200):
                yield pcm[i : i + 3200]

        async for frame in self._stream_audio_frames_from_iterator(
            morceaux(), in_sample_rate=TAUX, context_id=context_id
        ):
            yield frame


def cerveau_simule(
    reponses: dict[str, list[str]], *, delai_s: float = 0.05, journal: dict[str, Any] | None = None
) -> Any:
    """Un cerveau pour la prise : la réponse prévue pour la phrase (un mot clé), phrase par phrase, avec un délai."""
    journal = journal if journal is not None else {}

    async def tour(texte: str, dire: Callable[[str], Awaitable[None]]) -> None:
        journal.setdefault("recues", []).append(texte)
        cle = next((k for k in reponses if k in texte.lower()), "")
        try:
            for phrase in reponses.get(cle, ["Bien, monsieur."]):
                await asyncio.sleep(delai_s)
                await dire(phrase)
        except asyncio.CancelledError:
            journal["annulations"] = journal.get("annulations", 0) + 1
            raise

    return tour


# ── la fausse carte son ──────────────────────────────────────────────────────────────────────────────────────────────
class Scenario:
    """Ce que « dit » samir, et les repères de temps pour les mesures."""

    def __init__(
        self,
        question: bytes,
        longue: bytes,
        stop: bytes,
        *,
        attente_coupure_s: float = 0.4,
        pause_s: float = 1.5,
        attente_max_s: float = 5.0,
    ) -> None:
        self.question, self.longue, self.stop = question, longue, stop
        self.attente_coupure_s = attente_coupure_s  # après le début de sa réponse longue, avant « stop »
        self.pause_s = pause_s  # après sa réponse courte
        self.attente_max_s = attente_max_s  # Jarvis ne répond pas (phrase écartée) : on continue après ce délai
        self.jarvis_parle = asyncio.Event()
        self.reperes: dict[str, float] = {}


class EntreeFichiers(BaseInputTransport):
    def __init__(self, params: TransportParams, scenario: Scenario, fin: Callable[[], Awaitable[None]]) -> None:
        super().__init__(params)
        self.scenario, self.fin = scenario, fin
        self._jeu: asyncio.Task[None] | None = None

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)
        self._jeu = asyncio.create_task(self.jouer())

    async def dire(self, pcm: bytes) -> None:
        for i in range(0, len(pcm), PAS):
            await self.push_audio_frame(InputAudioRawFrame(audio=pcm[i : i + PAS], sample_rate=TAUX, num_channels=1))
            await asyncio.sleep(PAS / 2 / TAUX)

    async def attendre_parole(self, plafond_s: float) -> None:
        fin = time.monotonic() + plafond_s
        while not self.scenario.jarvis_parle.is_set() and time.monotonic() < fin:
            await self.dire(silence(0.1))

    async def jouer(self) -> None:
        s = self.scenario
        await self.dire(silence(0.3))
        await self.dire(s.question)  # 1. question simple
        s.reperes["fin_question"] = time.monotonic()
        s.jarvis_parle.clear()
        await self.attendre_parole(s.attente_max_s)
        await self.dire(silence(s.pause_s))  # sa réponse courte se termine
        await self.dire(s.longue)  # 2. coupure : question longue, puis « stop » pendant sa réponse
        s.reperes["fin_longue"] = time.monotonic()
        s.jarvis_parle.clear()
        await self.attendre_parole(s.attente_max_s)
        await self.dire(silence(s.attente_coupure_s))
        s.reperes["debut_stop"] = time.monotonic()
        await self.dire(s.stop)
        await self.dire(silence(min(1.0, s.pause_s)))
        await self.fin()


class SortieFichier(BaseOutputTransport):
    def __init__(self, params: TransportParams, scenario: Scenario) -> None:
        super().__init__(params)
        self.scenario = scenario
        self.pcm = bytearray()

    async def start(self, frame: StartFrame) -> None:
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame: OutputAudioRawFrame) -> bool:
        s = self.scenario
        if not s.jarvis_parle.is_set():
            s.jarvis_parle.set()
            s.reperes.setdefault("premier_son_1", time.monotonic())
            if "fin_longue" in s.reperes:
                s.reperes.setdefault("premier_son_2", time.monotonic())
        self.pcm.extend(frame.audio)
        await asyncio.sleep(len(frame.audio) / (frame.sample_rate * 2))  # rythme réel
        return True


# ── la mesure ────────────────────────────────────────────────────────────────────────────────────────────────────────
REPONSES = {
    "heure": ["Il est midi, monsieur."],
    "raconte": [f"Voici la partie {i} de l'histoire de la tour, monsieur." for i in range(1, 9)],
    "stop": ["Bien, monsieur."],
}
TRANSCRIPTIONS = ["Quelle heure est-il ?", "Raconte-moi l'histoire de la tour Eiffel.", "Stop, ça suffit."]


async def mesurer(
    scenario: Scenario,
    *,
    vad: VADAnalyzer,
    chemin_prise: Path,
    delai_cerveau_s: float = 0.3,
    identifiant: Any = None,
    entrer: Callable[[str, dict[str, Any] | None], bool] | None = None,
) -> dict[str, Any]:
    """Joue le scénario dans la vraie chaîne, avec la vraie prise et des services simulés ; rend les mesures.
    `delai_cerveau_s` : le temps simulé du cerveau avant chaque phrase. `entrer` : l'entrée de la prise (défaut : note
    la phrase et son locuteur, sans la chaîne des canaux de jarvis-core)."""
    journal: dict[str, Any] = {}
    entrees: list[tuple[str, dict[str, Any] | None]] = []

    def noter(texte: str, locuteur: dict[str, Any] | None) -> bool:
        entrees.append((texte, locuteur))
        return entrer(texte, locuteur) if entrer is not None else True

    prise = PriseVoix(
        cerveau_simule(REPONSES, delai_s=delai_cerveau_s, journal=journal),
        entrer=noter,
        interrompre=None,
        chemin=chemin_prise,
    )
    await prise.demarrer()
    params = TransportParams(
        audio_in_enabled=True, audio_out_enabled=True, audio_in_sample_rate=TAUX, audio_out_sample_rate=TAUX
    )
    tache: PipelineTask | None = None

    async def fin() -> None:
        assert tache is not None
        await tache.stop_when_done()

    sortie = SortieFichier(params, scenario)
    strategies = UserTurnStrategies(stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.2)])
    entree = EntreeFichiers(params, scenario, fin)
    voix = Voix(
        entree,
        sortie,
        stt=SttSimule(TRANSCRIPTIONS),
        tts=TtsSimule(),
        vad=vad,
        strategies=strategies,
        chemin_prise=chemin_prise,
        identifiant=identifiant,
    )
    voix.porte.eveiller(600)
    tache = PipelineTask(
        voix.pipeline, params=PipelineParams(enable_metrics=False), idle_timeout_secs=None, cancel_on_idle_timeout=False
    )
    voix.tache = tache
    try:
        await asyncio.wait_for(PipelineRunner(handle_sigint=False).run(tache), 60)
    finally:
        await voix.lien.fermer()
        await prise.arreter()
    r = scenario.reperes
    return {
        "phrases": voix.phrases,
        "fin_parole_premier_son_s": voix.latences,
        "phrase_premier_mot_s": voix.premiers_mots,
        "question_premier_son_s": round(r["premier_son_1"] - r["fin_question"], 3)
        if {"premier_son_1", "fin_question"} <= r.keys()
        else None,
        "interruptions": voix.interruptions,
        "coupures": voix.coupures,
        "annulee_au_cerveau": journal.get("annulations", 0) > 0,
        "recues_par_le_cerveau": journal.get("recues", []),
        "entrees": entrees,
        "voix_jarvis_s": round(len(sortie.pcm) / (TAUX * 2), 2),
        "_sortie_pcm": bytes(sortie.pcm),
    }


# ── le mot de réveil (evaluer.py d'Octop) ────────────────────────────────────────────────────────────────────────────
SEUILS = (0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7)
TRAME = 1280  # 80 ms à 16 kHz, comme openWakeWord
REFRACTAIRE_S = 2.0  # deux détections à moins de 2 s comptent pour une


def detections(scores: list[float], seuil: float, *, pas_s: float = TRAME / TAUX) -> int:
    """Combien de réveils dans une suite de scores (un par trame), deux réveils rapprochés comptant pour un."""
    n, derniere = 0, -1e9
    for i, v in enumerate(scores):
        t = i * pas_s
        if v >= seuil and t - derniere >= REFRACTAIRE_S:
            n += 1
            derniere = t
    return n


def scores_reveil(modele: Any, pcm: bytes, nom: str) -> list[float]:
    """Le score du mot de réveil à chaque trame de 80 ms (modèle openWakeWord déjà chargé)."""
    import numpy as np

    audio = np.frombuffer(pcm, dtype=np.int16)
    modele.reset()
    return [float(modele.predict(audio[i : i + TRAME])[nom]) for i in range(0, len(audio) - TRAME + 1, TRAME)]


def evaluer_reveil(banc: Path, modele_nom: str) -> dict[str, Any]:
    """Rejoue les prises du banc (reveil/<phrase>/<condition>/<source>/*.wav, bruit/<condition>/<source>/*.wav) dans un
    modèle openWakeWord DÉJÀ présent sur la machine : part des réveils détectés, fausses alertes par heure de bruit."""
    from openwakeword.model import Model  # aucun téléchargement : le modèle doit être installé

    modele = Model(wakeword_models=[modele_nom], inference_framework="onnx")
    nom = next(iter(modele.models))
    res: dict[str, Any] = {"modele": modele_nom, "reveil": {}, "bruit": {}}
    for dossier in sorted((banc / "reveil").glob("*/*/*")):
        maxi = [max(scores_reveil(modele, lire_wav(f), nom), default=0.0) for f in sorted(dossier.glob("*.wav"))]
        if maxi:
            res["reveil"][str(dossier.relative_to(banc / "reveil"))] = {
                "prises": len(maxi),
                "detectes": {str(s): round(sum(m >= s for m in maxi) / len(maxi), 3) for s in SEUILS},
            }
    for dossier in sorted((banc / "bruit").glob("*/*")):
        fichiers = sorted(dossier.glob("*.wav"))
        heures, compte = 0.0, dict.fromkeys(SEUILS, 0)
        for f in fichiers:
            pcm = lire_wav(f)
            heures += len(pcm) / 2 / TAUX / 3600
            sc = scores_reveil(modele, pcm, nom)
            for s in SEUILS:
                compte[s] += detections(sc, s)
        if fichiers:
            res["bruit"][str(dossier.relative_to(banc / "bruit"))] = {
                "heures": round(heures, 2),
                "fausses_alertes_par_heure": {str(s): round(compte[s] / heures, 2) if heures else None for s in SEUILS},
            }
    return res


# ── ligne de commande ────────────────────────────────────────────────────────────────────────────────────────────────
def _vad(nom: str) -> VADAnalyzer:
    if nom == "silero":
        from pipecat.audio.vad.silero import SileroVADAnalyzer  # modèle livré avec Pipecat, rien à télécharger

        return SileroVADAnalyzer()
    return VadEnergie(params=VADParams(start_secs=0.1, stop_secs=0.2))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Banc de mesure de la voix Pipecat (sans service).")
    p.add_argument("commande", nargs="?", default="mesure", choices=("mesure", "reveil"))
    p.add_argument("--question", type=Path)
    p.add_argument("--longue", type=Path)
    p.add_argument("--stop", type=Path)
    p.add_argument("--vad", choices=("energie", "silero"), default="energie")
    p.add_argument("--sortie", type=Path, help="dossier où écrire la voix de Jarvis (sortie.wav) et le bilan")
    p.add_argument("--banc", type=Path, help="reveil : le dossier des prises (reveil/, bruit/)")
    p.add_argument("--modele", default="hey_jarvis", help="reveil : modèle openWakeWord installé")
    a = p.parse_args(argv)
    if a.commande == "reveil":
        if a.banc is None:
            p.error("reveil : --banc est obligatoire")
        print(json.dumps(evaluer_reveil(a.banc, a.modele), ensure_ascii=False, indent=1))
        return 0
    sons = [
        lire_wav(f) if f else parole_synthetique(d, g)
        for f, d, g in ((a.question, 0.8, 1), (a.longue, 1.2, 2), (a.stop, 0.6, 3))
    ]
    from . import protocole

    chemin = protocole.dossier_execution() / f"voix-pipecat-banc-{time.time_ns()}.sock"
    res = asyncio.run(mesurer(Scenario(*sons), vad=_vad(a.vad), chemin_prise=chemin))
    pcm = res.pop("_sortie_pcm")
    if a.sortie:
        ecrire_wav(a.sortie / "sortie.wav", pcm, TAUX)
        (a.sortie / "bilan.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
