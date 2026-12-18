"""Garde-fous de la voix, sans E/S (testables sans micro : `_smoke_voice_guards.py`).

  - `NameDeaf`  : juste après une phrase qui contient son propre nom, le mot de réveil reste sourd un moment
                  (le tampon d'openWakeWord contient encore sa voix : il se réveillait sur « Jarvis » dit par Jarvis) ;
  - `addressed_to_brief` : pendant le brief, une phrase qui contient « Jarvis / Friday / brief / projet » lui est
                  bien adressée (les mots mal transcrits : « djarvis », « jarvi »…) ;
  - `BRIEF_FIXES` : JARVIS_BRIEF_FIXES=0 rend l'ancien comportement (relance du brief, phrases adressées).
"""
from __future__ import annotations

import os
import re

BRIEF_FIXES = os.environ.get("JARVIS_BRIEF_FIXES", "1") != "0"

_ADDRESSED = re.compile(r"d?jarvi|friday|fraida|fraide|brief|projet")
_NAME = re.compile(r"j\.?\s?a\.?\s?r\.?\s?v\.?\s?i\.?\s?s|friday|fraida", re.I)


def says_name(text: str) -> bool:
    return bool(_NAME.search(text or ""))


def addressed_to_brief(folded: str) -> bool:
    """`folded` = texte sans accents ni majuscules (agent._fold)."""
    return bool(_ADDRESSED.search(folded))


class NameDeaf:
    """Surdité du mot de réveil après une phrase où Jarvis / Friday a dit son nom (JARVIS_NAME_DEAF_S, 1,5 s ; 0 = off)."""

    def __init__(self, seconds: float | None = None) -> None:
        self.seconds = float(os.environ.get("JARVIS_NAME_DEAF_S", "1.5")) if seconds is None else seconds
        self._until = 0.0

    def spoke(self, said_name: bool, now: float) -> None:
        """À appeler à la FIN d'une phrase."""
        if said_name and self.seconds > 0:
            self._until = now + self.seconds

    def deaf(self, now: float) -> bool:
        return now < self._until
