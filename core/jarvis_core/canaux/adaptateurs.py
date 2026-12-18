"""Les adaptateurs fins : chaque porte d'entrée de Jarvis construit SON message, avec son origine et sa source en clair.

Les valeurs sont celles que chaque porte posait déjà elle-même avant l'étape 8c (rien de plus permissif) :

    porte                 origine     distance signalée   source en clair
    messageries           DISTANT     oui                 « Telegram », « Discord »
    téléphone (et ntfy)   APPAREIL    oui                 « téléphone »
    tablette              APPAREIL    oui                 « tablette »
    passerelle (Claude)   APPAREIL    oui                 « session Claude <nom> »
    satellite (Pi)        APPAREIL    non (comme avant)   la source annoncée, sinon « satellite »
    interface (HUD)       LOCAL       non                 « hud »
    clavier (orbe)        LOCAL       non                 « clavier »
    voix (micro du PC)    VOIX        non                 « voix »
"""

from __future__ import annotations

from typing import Any

from jarvis_core.socle.securite import garde

from .message import PROPRIETAIRE, SUR_PLACE, Identite, Message


def messagerie(nom: str, libelle: str, texte: str = "") -> Message:
    """Telegram, Discord : le transport n'appelle la chaîne qu'après avoir reconnu l'identifiant du propriétaire."""
    ident = Identite(True, PROPRIETAIRE.role, "identifiant du propriétaire")
    return Message(nom, texte, libelle, ident, garde.DISTANT)


def telephone(texte: str = "", appareil: str = "") -> Message:
    """La page du téléphone (et les boutons Oui / Non des notifications ntfy) : appareil reconnu par Tailscale."""
    ident = Identite(True, PROPRIETAIRE.role, "Tailscale" if appareil else "")
    return Message("telephone", texte, "téléphone", ident, garde.APPAREIL)


def tablette(texte: str = "") -> Message:
    return Message("tablette", texte, "tablette", PROPRIETAIRE, garde.APPAREIL)


def passerelle(nom: str) -> Message:
    """Une session Claude par la passerelle des satellites (jeton vérifié avant)."""
    return Message(
        "passerelle", "", f"session Claude {nom}", Identite(True, PROPRIETAIRE.role, "jeton"), garde.APPAREIL
    )


def satellite(source: Any = "") -> Message:
    """Le Pi du salon (ou la tablette par le même chemin). Comme avant l'étape 8c : origine APPAREIL, mais la distance
    n'est PAS signalée à `critique` (point à trancher par samir, voir le rapport de l'étape)."""
    return Message("satellite", "", str(source or "satellite")[:40], SUR_PLACE, garde.APPAREIL, signaler=False)


def hud(texte: str = "") -> Message:
    return Message("hud", texte, "hud", SUR_PLACE, garde.LOCAL)


def clavier(texte: str = "") -> Message:
    return Message("clavier", texte, "clavier", SUR_PLACE, garde.LOCAL)


def voix(texte: str = "") -> Message:
    return Message("voix", texte, "voix", SUR_PLACE, garde.VOIX)
