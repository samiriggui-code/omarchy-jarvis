"""Côté voix : qui a le droit de couper Jarvis quand il réfléchit ou parle.

Avant le 13/12, la moindre parole entendue annulait sa réponse : une conversation autour de lui, ou sa propre voix
reprise par le micro, le rendait muet. Pendant qu'il RÉFLÉCHIT, seuls son nom (« Jarvis… ») ou un ordre d'arrêt
(« stop », « tais-toi »…) le coupent ; le reste est oublié. Pendant qu'il PARLE, il se tait dès qu'on intervient (14/12 :
deux mots suffisent), sauf si c'est sa propre voix. Quand il ne répond pas, rien ne change : la première
parole ouvre le tour.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from pipecat.frames.frames import Frame, InterimTranscriptionFrame, TranscriptionFrame, VADUserStartedSpeakingFrame
from pipecat.turns.user_start.base_user_turn_start_strategy import BaseUserTurnStartStrategy

from jarvis_core.boucle import journal_voix
from jarvis_core.boucle.ecoute import contient_nom
from jarvis_core.socle.util.texte import cle_alnum

STOP = re.compile(r"^\W*(?:stop|tais[- ]toi|taisez[- ]vous|arr[êe]te[- ]toi|arr[êe]tez[- ]vous|chut|silence|[çc]a suffit)\b", re.I)
STOP_ENTIER = re.compile(r"^\W*(?:arr[êe]te|arr[êe]tez)\W*$", re.I)  # « arrête » tout seul, pas « arrête de courir »
REPRISE_MOTS = 2  # de quoi lui couper la parole : deux mots, pas un bruit ni un mot isolé
MEME_PHRASE_S = 1.0  # la fin de la transcription de SA demande arrive parfois juste après le début de la réponse


def ordre_de_couper(texte: str, dit: str = "", *, final: bool = True) -> str:
    """« nom », « stop » ou "" : ce texte coupe-t-il Jarvis ? `dit` : ce qu'il vient de dire lui-même (son écho ne le
    coupe pas). `final` faux : transcription encore en cours."""
    cle = cle_alnum(texte)
    if not cle or (dit and cle in cle_alnum(dit)):
        return ""
    if contient_nom(texte):
        return "nom"
    return "stop" if STOP.search(texte) or (final and STOP_ENTIER.match(texte)) else ""


def part_echo(texte: str, dit: str) -> float:
    """La part des mots entendus qui sont dans ce qu'il vient de dire (0 à 1)."""
    mots = [m for m in map(cle_alnum, texte.split()) if m]
    siens = {cle_alnum(m) for m in dit.split()}
    return sum(m in siens for m in mots) / len(mots) if mots else 0.0


def est_echo(texte: str, dit: str) -> bool:
    """Sa propre voix reprise par le micro : la plupart de ces mots sont dans ce qu'il vient de dire."""
    return part_echo(texte, dit) >= 0.6


class DebutDeTour(BaseUserTurnStartStrategy):
    """Le début d'un tour de parole : dès la première parole quand Jarvis est libre ; sur son nom ou « stop » quand il
    répond. `repond` : est-il en train de répondre ? `dit` : ses dernières phrases."""

    def __init__(
        self, repond: Callable[[], bool], dit: Callable[[], str], *, reprend: Callable[[], bool] = lambda: False, **kw: Any
    ) -> None:
        super().__init__(**kw)
        self._repond, self._dit, self._reprend = repond, dit, reprend
        self._depuis: float | None = None  # quand il a commencé à répondre
        self._parole = False  # une nouvelle parole a commencé depuis

    async def process_frame(self, frame: Frame) -> None:
        if not self._repond():
            self._depuis, self._parole = None, False
            if isinstance(frame, VADUserStartedSpeakingFrame | TranscriptionFrame | InterimTranscriptionFrame):
                await self.report_user_turn_started()
            return
        if self._depuis is None:
            self._depuis = time.monotonic()
        if isinstance(frame, VADUserStartedSpeakingFrame):
            self._parole = True
        elif isinstance(frame, TranscriptionFrame | InterimTranscriptionFrame):
            final = isinstance(frame, TranscriptionFrame)
            nouvelle = self._parole or time.monotonic() - self._depuis > MEME_PHRASE_S
            if par := ordre_de_couper(frame.text, self._dit(), final=final) if nouvelle else "":
                journal_voix.log("pipecat_coupe_par", par=par, depuis_s=time.monotonic() - self._depuis)
                await self.report_user_turn_started()
            elif (
                self._parole
                and self._reprend()
                and len(frame.text.split()) >= REPRISE_MOTS
                and not est_echo(frame.text, self._dit())
            ):
                # l'autre IA continue ou le coupe : il se tait et l'écoute. Des nombres, jamais le texte.
                journal_voix.log(
                    "pipecat_reprise",
                    echo=round(part_echo(frame.text, self._dit()), 2),
                    depuis_s=time.monotonic() - self._depuis,
                )
                await self.report_user_turn_started()
            elif final:
                journal_voix.log(  # jamais le texte : ce n'était pas pour lui
                    "pipecat_ignore",
                    car=len(frame.text),
                    echo=round(part_echo(frame.text, self._dit()), 2),
                    depuis_s=time.monotonic() - self._depuis,
                )
                await self.trigger_reset_aggregation()
