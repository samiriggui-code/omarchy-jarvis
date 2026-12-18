"""La boucle vocale de Jarvis (étape 9 du chantier « Jarvis structuré ») : la conversation en direct, en étapes nommées.

Deux moteurs, choisis par le réglage `voix.moteur` (``JARVIS_VOIX``, lu au démarrage) :

    classique   (défaut) la boucle d'origine, dans jarvis-core ; rien n'y change.
    pipecat     la voix tourne dans un processus à part (``boucle/pipecat/``, service jarvis-voix-pipecat) ; jarvis-core
                n'ouvre plus le micro et lui sert de cerveau par une prise locale (chaîne des canaux, origine VOIX).

La boucle classique, étape par étape (le chef d'orchestre reste ``desktop/agent.py``, découpé plus tard) :

    micro.py             santé du micro (silence numérique, lecture bloquée)
    ecoute.py            réveil et écoute : UNE machine à états (repos, écoute, réflexion, parole, coupure, suite)
    gardes.py            garde-fous de l'écoute (sourd à son propre nom, phrases adressées pendant le brief)
    fin_de_parole.py     quand la phrase est-elle finie (Silero, le volume en secours)
    transcription.py     STT : ElevenLabs Scribe, WAV → texte
    attente.py           tour du cerveau : la phrase d'attente selon la situation
    parole_anticipee.py  tour du cerveau → voix : la réponse dite phrase par phrase pendant qu'elle s'écrit
    synthese_flux.py     TTS : voix ElevenLabs en flux continu (pw-cat)
    coupure.py           coupure de parole (barge-in) : Silero, écho, corrélation avec sa propre voix
    journal_voix.py      le journal chiffré de la voix (voix.jsonl, jamais le texte)

Léger à l'import : rien n'est chargé ici que la lecture du réglage.
"""

from __future__ import annotations

import os

CLASSIQUE, PIPECAT = "classique", "pipecat"
MOTEURS = (CLASSIQUE, PIPECAT)


def moteur() -> str:
    """Le moteur de la boucle vocale (`voix.moteur`). Absent, vide ou inconnu : la boucle classique."""
    brut = (os.environ.get("JARVIS_VOIX") or "").strip().lower()
    return brut if brut in MOTEURS else CLASSIQUE


__all__ = ["CLASSIQUE", "MOTEURS", "PIPECAT", "moteur"]
