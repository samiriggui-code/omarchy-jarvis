"""Les erreurs de Jarvis : une seule classe, un code par famille, un message en français.

Règle E9 de samir : on ne rétrofite pas tout le code d'un coup. Le code neuf, ou celui qu'on range, lève
`JarvisError(CodeErreur.X, "message")` au lieu d'une exception maison ou d'un `RuntimeError` anonyme ; le code qui
l'attrape sait de quelle famille vient l'échec (le `code`) et peut dire le `message` tel quel à l'utilisateur.
"""

from __future__ import annotations

from enum import StrEnum


class CodeErreur(StrEnum):
    """La famille d'une erreur. La valeur (en clair) est celle qu'on journalise ou qu'on renvoie à l'interface."""

    CONFIG = "config"  # réglage absent, illisible ou hors bornes
    SECRET = "secret"  # clé, jeton ou mot de passe absent ou refusé
    CONNEXION = "connexion"  # service, appareil ou réseau injoignable
    OUTIL = "outil"  # un outil a échoué en s'exécutant
    GARDE = "garde"  # un garde-fou a refusé (accord du propriétaire, verrou enfant, action critique…)
    REGISTRE = "registre"  # manifeste de module illisible ou incohérent
    VOIX = "voix"  # écoute, transcription ou synthèse
    INTERNE = "interne"  # tout le reste : un défaut de Jarvis lui-même


class JarvisError(Exception):
    """Une erreur de Jarvis : `code` (sa famille) et `message` (en français, lisible par l'utilisateur)."""

    def __init__(self, code: CodeErreur, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        return f"[{self.code.value}] {self.message}"

    def __repr__(self) -> str:
        return f"JarvisError({self.code.name}, {self.message!r})"
