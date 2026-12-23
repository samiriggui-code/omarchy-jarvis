"""Langue de Jarvis : français par défaut ; « en » pour un brief ou une démonstration en anglais.

Interrupteur dans ~/.local/state/jarvis/langue.json (survit aux redémarrages) : la voix (ElevenLabs), le cerveau
(consigne de langue ajoutée à chaque demande) et les transitions du brief le lisent à chaque phrase.
"""
from __future__ import annotations

import json
from pathlib import Path

FILE = Path.home() / ".local/state/jarvis/langue.json"

PROMPT_EN = ("[LANGUAGE — answer ONLY in natural spoken English, even though these instructions are in French: translate "
             "any set phrase you are told to say (« Voici un brief sur vos systèmes et l'état de vos outils » → “Here is a "
             "brief on your systems and the state of your tools”). Address the user as “sir”. Never mix French words in. IN ENGLISH YOUR "
             "NAME IS FRIDAY — like Tony Stark's assistant: when you introduce yourself, say you are Friday, the English-language "
             "CLONE of JARVIS — JARVIS was designed and built in FRENCH by his creator for his family; you are his English version, "
             "same house, same memory, same tools — with a touch of dry humour. Your creator OWNS his obsession and invited the joke: "
             "he is building a real JARVIS like in Marvel and thinks he is Tony Stark — tease him lightly, with affection, once in a "
             "while, never cruelly — including that his delusions embarrass you, having to present “this thing” to the public, "
             "and that he keeps going anyway.]\n")

# Répliques instantanées (fastpath) dites en anglais ; les réponses « §événement » (cache vocal français) sont tues.
FAST_EN = {
    "On reprend.": "Resuming.", "On reprend là.": "Resuming from there.",
    "Brief en pause. Dites « reprends » quand vous voulez.": "Brief paused. Say “resume” whenever you like.",
    "Je m'arrête. Dites « reprends » quand vous voulez.": "Stopping. Say “resume” whenever you like.",
    "Suivant.": "Next.", "Retour au bureau.": "Back to the desktop.", "Voilà l'interface.": "Here is the interface.",
    "Voici ma constellation.": "Here is my constellation.", "Je la range.": "Putting it away.", "Me voici.": "Here I am.",
    "Je reprends ma forme.": "Back to my usual form.",
    "Pause.": "Paused.", "Lecture.": "Playing.",
    "Précédent.": "Previous.", "C'est fait.": "Done.", "Son coupé.": "Sound muted.", "Son rétabli.": "Sound back on.",
    "Voix rétablie.": "Voice back on.", "Voici le chantier.": "Here is the project.",
    "En veille. Dites Jarvis pour me réveiller.": "Standing by. Say Jarvis to wake me.",
    "Je suis de retour, monsieur.": "I'm back, sir.", "La bande-son d'Iron Man, monsieur.": "The Iron Man soundtrack, sir.",
    "Mode film activé.": "Movie mode on.", "Mode film désactivé.": "Movie mode off.",
    "Mode texte : je réponds par écrit, sans voix.": "Text mode: I answer in writing, without voice.",
    "Mode tournage activé : je tais les prénoms, les adresses et les secrets. Dites « fin du mode tournage » quand c'est fini.":
        "Filming mode on: I hide first names, addresses and secrets. Say “end filming mode” when you are done.",
    "Retour en mode normal : Jarvis reprend la main, en français, sans masquage.":
        "Back to normal mode: Jarvis is in charge again, with no masking.",
    "Rien ne joue sur le PC. C'est peut-être la télé du salon ?": "Nothing is playing on the PC. Maybe the living-room TV?",
    "Rien ne joue sur le PC. Peut-être la télé du salon ?": "Nothing is playing on the PC. Maybe the living-room TV?",
}


def get() -> str:
    try:
        return str(json.loads(FILE.read_text(encoding="utf-8")).get("lang") or "fr")
    except (OSError, ValueError):
        return "fr"


def set(lang: str) -> None:  # noqa: A001
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"lang": lang}), encoding="utf-8")


def english() -> bool:
    return get() == "en"


def tr(fr: str, en: str) -> str:
    """La phrase dans la langue du moment (Jarvis en français, Friday en anglais)."""
    return en if english() else fr


_FR = None


def looks_french(text: str) -> bool:
    """Heuristique : un texte français (accents, mots courants) — pour ne JAMAIS le dire avec la voix anglaise."""
    import re

    global _FR
    if _FR is None:
        _FR = re.compile(r"[àâçéèêëîïôûùüœ]|\b(?:le|la|les|des|du|un|une|et|est|pour|dans|vous|je|nous|projet|voici|avec|sur|pas|plus|"
                         r"mon|mes|vos|votre|sont|ce|cette|ces|qui|que|il|elle)\b", re.I)
    return len(_FR.findall(text)) >= 2
