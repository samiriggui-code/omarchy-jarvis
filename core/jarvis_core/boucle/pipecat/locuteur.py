"""Côté voix : qui parle ? Le son de l'énoncé en cours, et l'identification par voice/speaker_id.py.

La même interface que la boucle classique (`SpeakerIdentifier.identify(pcm) → Verdict`, profils de
JARVIS_SPEAKER_DIR), avec un seul moteur : ECAPA-TDNN de SpeechBrain (speechbrain/spkrec-ecapa-voxceleb, Apache 2.0,
décision du plan « Jarvis structuré »). Le moteur ONNX (exports WeSpeaker / 3D-Speaker) n'est jamais chargé ici.

Désactivé par défaut (JARVIS_SPEAKER_ID=1 pour l'activer). Sans SpeechBrain installé, ou sans profil humain enrôlé
avec ce moteur, la fonction reste inactive : chaque phrase passe, verdict « inactif », comme aujourd'hui.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger("jarvis.boucle.pipecat")

TAUX = 16000
MOTEUR = "speechbrain"


class Enonce:
    """Le son de l'énoncé en cours (16 kHz mono int16), en mémoire seulement (repris de voix-pc/locuteur.py).

    La chaîne appelle `debut()` (la personne commence à parler), `ajouter()` (chaque morceau de son passé par la porte)
    et `fin()` (elle s'arrête) ; le cerveau prend l'énoncé avec `prendre()` au moment d'envoyer la phrase. 0,5 s d'avant
    le début est gardée (le VAD se déclenche un peu après le premier son).
    """

    AVANT_S = 0.5
    MAX_S = 30.0

    def __init__(self) -> None:
        self._avant: list[bytes] = []
        self._courant: list[bytes] | None = None
        self._pret = b""

    def ajouter(self, pcm: bytes) -> None:
        if self._courant is not None:
            if sum(map(len, self._courant)) < self.MAX_S * TAUX * 2:
                self._courant.append(pcm)
            return
        self._avant.append(pcm)
        while sum(map(len, self._avant)) > self.AVANT_S * TAUX * 2 and len(self._avant) > 1:
            self._avant.pop(0)

    def debut(self) -> None:
        if self._courant is None:
            self._courant, self._avant = list(self._avant), []

    def fin(self) -> None:
        if self._courant is not None:
            self._pret += b"".join(self._courant)  # plusieurs morceaux d'un même tour s'additionnent
            self._courant = None

    def prendre(self) -> bytes:
        """L'énoncé terminé, en PCM 16 bits (vidé ensuite : chaque son n'est jugé qu'une fois, puis oublié)."""
        brut, self._pret = self._pret, b""
        return brut[: len(brut) - len(brut) % 2]


def actif() -> bool:
    from jarvis_core.voice import speaker_id

    return speaker_id.enabled()


def charger() -> Any | None:
    """L'identifiant prêt (ECAPA de SpeechBrain), ou None : fonction coupée, SpeechBrain absent, aucun humain enrôlé."""
    from jarvis_core.voice import speaker_id

    if not speaker_id.enabled():
        return None
    moteur = speaker_id.load_embedder(MOTEUR)
    if moteur is None:
        logger.warning("qui parle : SpeechBrain indisponible dans l'environnement de la voix, fonction inactive")
        return None
    ident = speaker_id.SpeakerIdentifier(moteur, speaker_id.ProfileStore().load())
    if not ident.active:
        logger.warning("qui parle : aucun membre du foyer enrôlé avec ECAPA (à réenrôler), fonction inactive")
        return None
    return ident


def juger(identifiant: Any, pcm: bytes) -> Any:
    """Le verdict de voice/speaker_id.py pour cet énoncé (numpy importé ici seulement)."""
    import numpy as np

    return identifiant.identify(np.frombuffer(pcm, dtype=np.int16).copy())
