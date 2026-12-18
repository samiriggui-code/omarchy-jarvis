"""Santé du micro (14/10) : repérer un micro qui ne livre plus rien, au lieu d'un Jarvis sourd sans le savoir.

Le micro de Jarvis lit la source PipeWire « sans écho » (jarvis_aec_source). C'est un nœud virtuel : si la webcam
décroche (USB, ALSA), il reste là et livre du SILENCE NUMÉRIQUE (des zéros). Le flux de sounddevice reste ouvert, aucune
erreur ne remonte, et Jarvis n'entend plus rien. Un vrai micro, même dans une pièce calme, n'est jamais à zéro exact :
il y a toujours un souffle.

`MicHealth` (sans E/S, testable sans micro : `_smoke_micro.py`) :
  - `feed(x, overflowed)` à chaque bloc lu : rend "silence" quand le micro est resté muet (crête ≤ 1) pendant
    JARVIS_MIC_DEAD_S secondes (défaut 4). Après une réouverture qui retombe dans le silence, le délai double (jusqu'à
    60 s) : une webcam coupée au bouton ne fait pas rouvrir le micro toutes les 4 s ;
  - compte les débordements (`overflowed` de sounddevice : le fil du micro a pris du retard, l'audio est perdu) et
    rend un résumé par minute (`overflow_summary`) ;
  - `stalled(now)` : aucune lecture depuis JARVIS_MIC_STALL_S secondes (défaut 5) — la lecture est bloquée. Seulement
    noté pour l'instant (couper un flux PortAudio depuis un autre fil n'est pas sûr) : la mesure dira s'il faut aller
    plus loin.

Ce qu'en fait l'agent (2/11, défaut 5 : 2 032 réouvertures) : le silence est signalé UNE fois (machine à états,
`ecoute.MicroMuet`), la fenêtre de suite attend le prochain geste, le flux n'est plus rouvert en boucle ; il ne l'est
que si un périphérique change, et sans recharger les modèles. ``JARVIS_MIC_WATCHDOG=0`` : jamais de réouverture.

La source lue (17/11) : par défaut, la source par défaut de PipeWire (comportement d'origine). Le réglage
`ecoute.micro_source` (JARVIS_MIC_SOURCE, ex. « jarvis_aec_source ») la fixe : `diriger()` déplace les flux de capture
DE CE PROCESSUS vers ce nœud (`pactl move-source-output`, comme `jarvis-audio`), dans la voix classique comme dans la
voix Pipecat. Seul ce processus est touché : ni la source par défaut, ni pw-play, ni les autres applications.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from jarvis_core.socle.util.env import lire_float as _env_float

BLOCK_S = 1280 / 16000


def watchdog_enabled() -> bool:
    return os.environ.get("JARVIS_MIC_WATCHDOG", "1").strip() != "0"


class MicHealth:
    def __init__(
        self,
        *,
        dead_s: float | None = None,
        stall_s: float | None = None,
        block_s: float = BLOCK_S,
        peak_dead: int = 1,
        max_dead_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.base_dead_s = _env_float("JARVIS_MIC_DEAD_S", 4.0) if dead_s is None else dead_s
        self.dead_s = self.base_dead_s
        self.stall_s = _env_float("JARVIS_MIC_STALL_S", 5.0) if stall_s is None else stall_s
        self.block_s, self.peak_dead, self.max_dead_s = block_s, peak_dead, max_dead_s
        self._clock = clock
        self._dead_blocks = 0
        self.last_peak = 0  # crête du dernier bloc (le signal revient-il ?)
        self.alive = False  # au moins un bloc avec du signal depuis l'ouverture
        self.last_read = clock()
        self.overflows = 0  # depuis le dernier résumé
        self.overflows_total = 0
        self._summary_t = clock()

    def feed(self, x: Any, overflowed: bool = False) -> str | None:
        self.last_read = self._clock()
        if overflowed:
            self.overflows += 1
            self.overflows_total += 1
        peak = int(np.max(np.abs(np.asarray(x, dtype=np.int32)))) if len(x) else 0
        self.last_peak = peak
        if peak > self.peak_dead:
            self._dead_blocks = 0
            if not self.alive:
                self.alive = True
                self.dead_s = self.base_dead_s  # le micro revit : le délai repart du réglage
            return None
        self._dead_blocks += 1
        if self._dead_blocks * self.block_s >= self.dead_s:
            self._dead_blocks = 0
            return "silence"
        return None

    def reopened(self) -> None:
        """Le micro a été rouvert après un silence : s'il n'a jamais revécu, on attendra deux fois plus la prochaine fois."""
        if not self.alive:
            self.dead_s = min(self.max_dead_s, self.dead_s * 2)
        self.alive = False
        self._dead_blocks = 0
        self.last_read = self._clock()

    def overflow_summary(self, every_s: float = 60.0) -> int | None:
        """Le nombre de débordements de la dernière minute, une fois par minute, s'il y en a eu."""
        now = self._clock()
        if now - self._summary_t < every_s:
            return None
        self._summary_t = now
        n, self.overflows = self.overflows, 0
        return n or None

    def stalled(self, now: float | None = None) -> bool:
        return ((self._clock() if now is None else now) - self.last_read) > self.stall_s


# ── la source lue (ecoute.micro_source) ──────────────────────────────────────────────────────────────────────────────
def source_choisie() -> str:
    """Le nœud PipeWire que lit le micro de Jarvis (JARVIS_MIC_SOURCE) ; "" : la source par défaut, comme avant."""
    return os.environ.get("JARVIS_MIC_SOURCE", "").strip()


Lanceur = Callable[[list[str]], "subprocess.CompletedProcess[str]"]


def _lancer(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, timeout=5, check=False)


def flux_du_processus(sortie_pactl: str, pid: int) -> list[int]:
    """Les numéros des flux de capture (« Source Output #N ») ouverts par le processus `pid`, d'après
    `pactl list source-outputs`."""
    flux: list[int] = []
    courant: int | None = None
    for ligne in sortie_pactl.splitlines():
        if m := re.match(r"\s*Source Output #(\d+)", ligne):
            courant = int(m.group(1))
        elif courant is not None and re.search(rf'application\.process\.id = "{pid}"', ligne):
            flux.append(courant)
            courant = None
    return flux


def diriger(source: str, pid: int | None = None, lancer: Lanceur = _lancer) -> int:
    """Déplace les flux de capture du processus `pid` (celui-ci par défaut) vers `source` → nombre déplacé (0 : aucun
    flux encore ouvert, ou PipeWire injoignable). Rien n'est fait sans source."""
    if not source:
        return 0
    try:
        sortie = lancer(["pactl", "list", "source-outputs"]).stdout or ""
        flux = flux_du_processus(sortie, os.getpid() if pid is None else pid)
        return sum(lancer(["pactl", "move-source-output", str(n), source]).returncode == 0 for n in flux)
    except (OSError, subprocess.SubprocessError):
        return 0
