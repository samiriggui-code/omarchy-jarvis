"""Le service jarvis-voix-pipecat : la voix de Jarvis dans son propre processus (étape 9, décision E7).

    micro → porte (raccourci ou orbe) → Scribe temps réel → fin de tour (Silero + Smart Turn v3)
          → jarvis-core (prise locale, origine VOIX) → voix ElevenLabs en flux → enceintes

Réveil : par son nom (« Jarvis », « Hey Jarvis » : reveil.py, en local), par le raccourci clavier ou par l'orbe.

    python -m jarvis_core.boucle.pipecat.service lancer     démarre le service (premier plan)
    python -m jarvis_core.boucle.pipecat.service parler     réveille Jarvis : il écoute (bip), jusqu'à 30 s de silence
    python -m jarvis_core.boucle.pipecat.service dormir     le rendort
    python -m jarvis_core.boucle.pipecat.service etat       éveillé ou non

Tourne dans son propre environnement Python (protocole.environnement_voix(), voir core/requirements-voix.txt), avec
jarvis_core sur son chemin. Il n'a de sens qu'avec jarvis-core réglé sur JARVIS_VOIX=pipecat (qui n'ouvre plus le
micro et sert la prise du cerveau). Clé ElevenLabs : celle de jarvis-core (trousseau ou core/.env) ; voix et réglages :
ceux du cache vocal (data/voice/cache_config.yaml), pour que les deux voix sonnent pareil.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import socket
import struct
import subprocess
import sys
import wave
from typing import Any

from jarvis_core.boucle import journal_voix

from . import protocole

logger = logging.getLogger("jarvis.boucle.pipecat")
TAUX_ENTREE, TAUX_SORTIE = 16000, 24000


# ── réglages ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def reglages_voix() -> dict[str, Any]:
    """Clé, voix, modèle et réglages ElevenLabs : les mêmes que la voix de jarvis-core."""
    from jarvis_core.connexions.elevenlabs import client as el

    cle = el._read_key()
    if not cle:
        raise SystemExit("ELEVENLABS_API_KEY absente (trousseau de Jarvis ou core/.env).")
    conf: dict[str, Any] = {}
    try:
        import yaml

        conf = (yaml.safe_load(el.CONFIG_PATH.read_text(encoding="utf-8")) or {}).get("elevenlabs") or {}
    except (ImportError, OSError, ValueError) as exc:
        logger.warning("voix pipecat · cache_config.yaml illisible (%s) : réglages par défaut", exc)
    voix = os.environ.get("JARVIS_ELEVENLABS_VOICE_JARVIS", "").strip() or conf.get("voice_id")
    if not voix:
        raise SystemExit("Aucune voix ElevenLabs (data/voice/cache_config.yaml ou voix.voix_jarvis).")
    reglages = conf.get("voice_settings") or {}
    return {
        "cle": cle,
        "voix": voix,
        "modele": os.environ.get("JARVIS_ELEVENLABS_LIVE_MODEL", "eleven_flash_v2_5"),
        "reglages": {k: reglages[k] for k in ("stability", "similarity_boost", "style", "speed") if k in reglages},
    }


def services_elevenlabs(reglages: dict[str, Any]) -> tuple[Any, Any]:
    """(STT, TTS) : Scribe temps réel et la voix en flux , « Jarvis » comme mot clé. L'écoute reste en français même quand
    Friday parle anglais (réglage du 13/12 : elle comprend aussi l'anglais de l'autre IA)."""
    from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService
    from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
    from pipecat.transcriptions.language import Language

    stt = ElevenLabsRealtimeSTTService(
        api_key=reglages["cle"],
        settings=ElevenLabsRealtimeSTTService.Settings(language=Language.FR, keyterms=["Jarvis"]),
    )
    tts = ElevenLabsTTSService(
        api_key=reglages["cle"],
        settings=ElevenLabsTTSService.Settings(
            voice=reglages["voix"], model=reglages["modele"], language=Language.FR, **reglages["reglages"]
        ),
    )
    return stt, tts


# ── commandes (raccourci clavier) ────────────────────────────────────────────────────────────────────────────────────
def commande(texte: str) -> int:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(3)
            s.connect(str(protocole.chemin_commandes()))
            s.sendall(texte.encode() + b"\n")
            print(s.recv(4096).decode().strip())
        return 0
    except OSError:
        print("jarvis-voix-pipecat ne tourne pas.")
        return 1


def bip(frequence: int = 990, duree_s: float = 0.12) -> None:
    """Petit bip de réveil, joué par la sortie par défaut (repris de voix-pc)."""
    chemin = protocole.dossier_execution() / f"bip-{frequence}.wav"
    if not chemin.exists():
        chemin.parent.mkdir(parents=True, exist_ok=True)
        n = int(TAUX_ENTREE * duree_s)
        with wave.open(str(chemin), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(TAUX_ENTREE)
            w.writeframes(
                b"".join(
                    struct.pack(
                        "<h", int(5000 * math.sin(2 * math.pi * frequence * i / TAUX_ENTREE) * min(1, (n - i) / 400))
                    )
                    for i in range(n)
                )
            )
    subprocess.Popen(["pw-play", str(chemin)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def _servir_commandes(voix: Any) -> asyncio.AbstractServer:
    async def client(lecteur: asyncio.StreamReader, ecrivain: asyncio.StreamWriter) -> None:
        ordre = (await lecteur.readline()).decode().strip()
        if ordre == "parler":
            bip()
            await voix.ecouter("raccourci")
            reponse = "à l'écoute"
        elif ordre == "dormir":
            voix.porte.endormir()
            await voix.signaler("idle")
            reponse = "endormi"
        elif ordre == "etat":
            reponse = "éveillé" if voix.porte.eveille else "endormi"
        elif ordre.startswith("say "):
            await voix.dire_tape(ordre[4:])
            reponse = "envoyé"
        else:
            reponse = f"ordre inconnu : {ordre}"
        ecrivain.write(reponse.encode() + b"\n")
        await ecrivain.drain()
        ecrivain.close()

    chemin = protocole.chemin_commandes()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.unlink(missing_ok=True)
    serveur = await asyncio.start_unix_server(client, path=str(chemin))
    os.chmod(chemin, 0o600)
    return serveur


async def diriger_micro(essais: int = 20, pause_s: float = 0.5) -> int:
    """ecoute.micro_source (JARVIS_MIC_SOURCE) : dès que le flux du micro est ouvert, il est déplacé vers ce nœud
    (boucle/micro.py, mêmes règles que la voix classique). → nombre de flux déplacés (0 : réglage vide ou rien trouvé)."""
    from jarvis_core.boucle import micro

    source = micro.source_choisie()
    if not source:
        return 0
    for _ in range(essais):
        if dirige := await asyncio.to_thread(micro.diriger, source):
            logger.info("voix pipecat · micro dirigé vers %s (%d flux)", source, dirige)
            journal_voix.log("pipecat_micro_source", dirige=dirige)
            return dirige
        await asyncio.sleep(pause_s)
    logger.warning("voix pipecat · micro non dirigé vers %s (aucun flux de capture trouvé)", source)
    return 0


# ── le service ───────────────────────────────────────────────────────────────────────────────────────────────────────
async def lancer() -> None:
    from pipecat.pipeline.runner import PipelineRunner
    from pipecat.pipeline.task import PipelineParams, PipelineTask
    from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

    from jarvis_core.socle.config import config, secrets

    from . import locuteur, reveil
    from .chaine import Voix

    config.appliquer()  # mêmes réglages et secrets que jarvis-core
    secrets.appliquer()
    reglages = reglages_voix()
    stt, tts = services_elevenlabs(reglages)
    transport = LocalAudioTransport(
        LocalAudioTransportParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_sample_rate=TAUX_ENTREE,
            audio_out_sample_rate=TAUX_SORTIE,
        )
    )
    identifiant = await asyncio.to_thread(locuteur.charger)
    journal_voix.log("pipecat_locuteur_actif" if identifiant is not None else "pipecat_locuteur_inactif")
    mot = await asyncio.to_thread(reveil.charger)
    journal_voix.log("pipecat_reveil_nom_actif" if mot is not None else "pipecat_reveil_nom_inactif")
    from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
    from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
    from pipecat.turns.user_turn_strategies import UserTurnStrategies

    fin_de_tour = LocalSmartTurnAnalyzerV3()  # celui que Pipecat prend par défaut, gardé en main pour le dialogue
    voix = Voix(
        transport.input(),
        transport.output(),
        stt=stt,
        tts=tts,
        vad=_vad(),
        identifiant=identifiant,
        reveil=mot,
        strategies=UserTurnStrategies(stop=[TurnAnalyzerUserTurnStopStrategy(turn_analyzer=fin_de_tour)]),
        fin_de_tour=fin_de_tour,
        voix_de_jarvis=reglages["voix"],
    )
    # Jarvis attend souvent longtemps entre deux phrases : jamais d'arrêt pour inactivité (Pipecat coupe après 5 min).
    voix.tache = PipelineTask(
        voix.pipeline, params=PipelineParams(enable_metrics=True), idle_timeout_secs=None, cancel_on_idle_timeout=False
    )
    serveur = await _servir_commandes(voix)

    async def veilleur() -> None:
        """Repasse l'orbe au repos quand la fenêtre d'écoute se referme sans parole, et garde le lien avec jarvis-core
        (relié dès le démarrage, relié de nouveau toutes les 2 s après un redémarrage du Core)."""
        n = 0
        while True:
            if n % 4 == 0:
                await voix.lien.garder_relie()
            n += 1
            await asyncio.sleep(0.5)
            if voix.etat_courant == "listening" and not voix.porte.eveille:
                await voix.signaler("idle")

    tache_veilleur = asyncio.create_task(veilleur(), name="voix-pipecat-veilleur")
    tache_micro = asyncio.create_task(diriger_micro(), name="voix-pipecat-micro")
    journal_voix.log("pipecat_demarrage", modele_tts=reglages["modele"])
    try:
        async with serveur:
            await PipelineRunner(handle_sigint=True).run(voix.tache)
    finally:
        tache_veilleur.cancel()
        tache_micro.cancel()
        protocole.chemin_commandes().unlink(missing_ok=True)
        await voix.lien.fermer()
        journal_voix.log("pipecat_arret")


FIN_SILENCE_S = 0.5  # silence (s) après lequel le VAD juge que la personne a fini (Smart Turn tranche ensuite)

def _vad() -> Any:
    """Silero avec le volume minimal du réglage ecoute.pipecat_volume_min (0,25 par défaut ; 0,6 chez Pipecat, trop haut
    pour le micro sans écho de ce PC : la voix n'était jamais détectée) et le silence de fin de parole
    ecoute.pipecat_fin_silence_s (0,5 s par défaut ; 0,2 s chez Pipecat : le 19/12, 44 % des fins de parole étaient
    suivies d'une reprise moins d'une seconde après, une respiration suffisait à clore la phrase)."""
    import os

    from pipecat.audio.vad.silero import SileroVADAnalyzer
    from pipecat.audio.vad.vad_analyzer import VADParams

    try:
        volume = float(os.environ.get("JARVIS_PIPECAT_VOLUME_MIN") or 0.25)
    except ValueError:
        volume = 0.25
    try:
        silence = float(os.environ.get("JARVIS_PIPECAT_FIN_SILENCE_S") or FIN_SILENCE_S)
    except ValueError:
        silence = FIN_SILENCE_S
    return SileroVADAnalyzer(
        params=VADParams(min_volume=max(0.0, min(1.0, volume)), stop_secs=max(0.1, min(3.0, silence)))
    )


def main(argv: list[str]) -> int:
    ordre = argv[1] if len(argv) > 1 else "lancer"
    if ordre == "lancer":
        logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
        asyncio.run(lancer())
        return 0
    if ordre in ("parler", "dormir", "etat"):
        return commande(ordre)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
