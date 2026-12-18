"""Fin de parole : quand la phrase de samir est-elle finie ?

Avant, seul le volume (RMS) décidait : un bloc au-dessus du seuil = parole. Une télé ou un ventilateur assez fort
ne laissait donc jamais venir le silence, et l'écoute tournait jusqu'à son plafond de 15 s.

Ici, Silero VAD (celui d'openWakeWord, déjà chargé pour le barge-in, cf. barge.py) décide si un bloc de 80 ms est
de la PAROLE. Le seuil RMS reste en secours : Silero absent, en erreur, ou désactivé → l'ancienne règle du volume.
Un plancher de volume (JARVIS_ENDPOINT_FLOOR × seuil) écarte en plus une voix lointaine que Silero entendrait.

Deux questions distinctes (doc Grok Voice : le gate de transcription est séparé de la fin de tour) :
  - « est-ce de la parole ? » : Silero au-dessus d'une probabilité, et un plancher de volume. Après « Hey Jarvis »,
    le mot de réveil a déjà décidé qu'on lui parle : la probabilité demandée baisse (PROB_WAKE), au lieu de jeter
    une demande dite doucement (journal du 16/10 : Silero 0,2 à 0,3, volume 294, « rien entendu »).
  - « le tour est-il fini ? » : un silence court suffit quand la voix a BAISSÉ sur les derniers blocs de parole
    (fin de phrase, intonation descendante) ; une voix coupée net en plein niveau (pause au milieu d'une phrase)
    attend le silence long. Grok tranche à 400 ms avec un modèle de fin de tour ; ici 1,0 s / 1,5 s.

Aucune E/S : `agent.py` passe les blocs du micro. Testable sans micro (`_smoke_endpoint.py`).

Activation : ``JARVIS_ENDPOINT_VAD=1`` (défaut 0 = volume seul, comme avant). Réglages :
  JARVIS_END_SILENCE        silence de fin de phrase quand la voix a baissé, en secondes (défaut 1.0)
  JARVIS_END_SILENCE_MAX    silence quand la voix s'est arrêtée en plein niveau (défaut 1.5 ; = END_SILENCE pour
                            revenir à un silence fixe)
  JARVIS_END_FALL           « la voix a baissé » = moyenne des 3 derniers blocs de parole < FALL × p90 de la phrase
                            (défaut 0.5)
  JARVIS_ENDPOINT_PROB      probabilité Silero minimale pour « parole » (défaut 0.8 : le vrai Silero
                            donne jusqu'à 0,75 sur un bruit blanc fort)
  JARVIS_ENDPOINT_PROB_WAKE probabilité demandée juste après « Hey Jarvis » (défaut 0.2)
  JARVIS_ENDPOINT_FLOOR     plancher de volume, en fraction du seuil RMS (défaut 0.4 ; 0 = Silero seul)
"""
from __future__ import annotations

import logging
import os
from collections import deque
from typing import Any, Callable
from jarvis_core.socle.util.env import lire_float as _env_float

logger = logging.getLogger("jarvis.desktop.endpoint")

BLOCK_S = 1280 / 16000          # 80 ms, comme agent.BLOCK


def vad_enabled() -> bool:
    return os.environ.get("JARVIS_ENDPOINT_VAD", "0").strip() == "1"


def end_silence() -> float:
    """Silence de fin de phrase quand la voix a baissé (défaut 1,0 s ; 1,5 = l'ancien réglage fixe)."""
    return _env_float("JARVIS_END_SILENCE", 1.0)


def end_silence_max() -> float:
    """Silence demandé quand la voix s'est arrêtée en plein niveau (pause au milieu d'une phrase)."""
    return _env_float("JARVIS_END_SILENCE_MAX", 1.5)


def default_prob() -> float:
    return _env_float("JARVIS_ENDPOINT_PROB", 0.8)


def wake_prob() -> float:
    """Probabilité Silero demandée juste après « Hey Jarvis » : jamais plus haute que la probabilité normale."""
    return min(_env_float("JARVIS_ENDPOINT_PROB_WAKE", 0.2), default_prob())


def load_vad() -> Callable[[Any], float] | None:
    """Silero VAD d'openWakeWord, ou None (désactivé, ou pas de modèle : on reste sur le volume)."""
    if not vad_enabled():
        return None
    try:
        from .coupure import _silero

        return _silero()
    except Exception as exc:  # noqa: BLE001
        logger.warning("fin de parole : Silero indisponible (%s), seuil de volume seul", exc)
        return None


class Endpointer:
    """Compte parole et silence bloc par bloc ; `feed()` rend True quand la phrase est finie."""

    def __init__(
        self,
        vad: Callable[[Any], float] | None,
        thresh: float,
        *,
        silence_s: float | None = None,
        prob: float | None = None,
        floor: float | None = None,
        block_s: float = BLOCK_S,
        silence_max_s: float | None = None,
        fall: float | None = None,
    ) -> None:
        self.vad = vad
        self.thresh = thresh
        self.silence_s = end_silence() if silence_s is None else silence_s
        # Jamais moins que le silence court : `silence_max_s=silence_s` rend un silence fixe.
        self.silence_max_s = max(self.silence_s, end_silence_max() if silence_max_s is None else silence_max_s)
        self.fall = _env_float("JARVIS_END_FALL", 0.5) if fall is None else fall
        self.prob = default_prob() if prob is None else prob
        self.floor = _env_float("JARVIS_ENDPOINT_FLOOR", 0.4) if floor is None else floor
        self.block_s = block_s
        self.spoke = False
        self.silent = 0.0
        self.max_p = 0.0                   # diagnostic : la plus forte probabilité Silero de la capture
        self.max_rms = 0.0
        self._parole: list[float] = []     # niveau de chaque bloc de parole (p90 = le niveau de la phrase)
        self._queue: deque[float] = deque(maxlen=3)   # les 3 derniers blocs de parole (240 ms)
        reset = getattr(vad, "reset", None)
        if reset is not None:
            try:
                reset()                    # Silero garde un état : une nouvelle capture repart de zéro
            except Exception:  # noqa: BLE001
                pass

    @property
    def using_vad(self) -> bool:
        return self.vad is not None

    def is_speech(self, x: Any, rms: float) -> bool:
        self.max_rms = max(self.max_rms, rms)
        if self.vad is None:
            return rms > self.thresh
        try:
            p = float(self.vad(x))
        except Exception as exc:  # noqa: BLE001
            logger.warning("fin de parole : Silero en erreur (%s), retour au seuil de volume", exc)
            self.vad = None                # pour le reste de la capture
            return rms > self.thresh
        self.max_p = max(self.max_p, p)
        return p >= self.prob and rms > self.thresh * self.floor

    @property
    def fin_douce(self) -> bool:
        """La voix a baissé sur les derniers blocs de parole : c'est une fin de phrase, le silence court suffit."""
        if len(self._queue) < 3 or len(self._parole) < 4:
            return False
        tri = sorted(self._parole)
        p90 = tri[min(len(tri) - 1, int(0.9 * len(tri)))]
        if p90 <= 0:
            return False
        return sum(self._queue) / len(self._queue) < self.fall * p90

    def silence_requis(self) -> float:
        return self.silence_s if self.fin_douce else self.silence_max_s

    def feed(self, x: Any, rms: float, *, listening: bool = True) -> bool:
        """Un bloc du micro. `listening=False` : bloc ignoré comme parole (fin du mot de réveil), il compte en silence."""
        if listening and self.is_speech(x, rms):
            self.spoke, self.silent = True, 0.0
            if len(self._parole) < 400:          # 32 s au plus : largement une phrase
                self._parole.append(rms)
            self._queue.append(rms)
            return False
        self.silent += self.block_s
        return self.spoke and self.silent > self.silence_requis()
