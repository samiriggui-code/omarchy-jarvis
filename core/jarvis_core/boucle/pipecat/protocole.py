"""La prise entre la voix Pipecat et jarvis-core : un socket Unix (0600), une ligne JSON par paquet.

jarvis-core écoute (prise.py), le service de la voix s'y connecte (chaine.py). Paquets :

    voix → Core   {"type": "phrase", "texte": "…", "locuteur": {…} | absent}   une phrase dite (ou tapée à l'orbe)
                  "tapee": true si elle est écrite (dialogue avec une autre IA : elle vient de samir)
                  {"type": "annuler"}                                         coupé : la réponse en cours s'arrête
                  {"type": "etat", "etat": "idle|listening|thinking|speaking", "coupe": true s'il a été coupé}  pour l'orbe et l'interface
                  {"type": "bouche", "f": [ouvert, rond, large, dents]}     forme de la bouche, au moment où le son se joue
                  {"type": "niveau", "v": 0.0-1.0}                            niveau sonore, pour l'orbe
    Core → voix   {"type": "mot", "texte": "…", "timbre": {…}}                une phrase de la réponse, à dire
                  {"type": "fin"} | {"type": "erreur"} | {"type": "refus"}    fin du tour
                  {"type": "annonce", "texte": "…", "timbre": {…}}            Jarvis parle de lui-même
                  {"type": "ecouter"} | {"type": "stop"}                       clic sur l'orbe, commande « stop »

Le timbre dit avec quelle voix dire CETTE phrase : {"qui": clé du persona ou "jarvis", "voix": identifiant ElevenLabs
("" : la voix habituelle de Jarvis), "langue": "fr" | "en"}. Il est relu à chaque phrase : changer de persona au milieu
d'une réponse change la voix dès la phrase suivante.

Le verdict du locuteur ne transporte jamais l'empreinte : statut, nom, score, propriétaire, adulte.
Sans dépendance : importé des deux côtés.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

VERSION = 1
CHAMPS_LOCUTEUR = ("status", "name", "score", "owner", "adult")
ETATS = ("idle", "listening", "thinking", "speaking")
LIGNE_MAX = 1 << 20  # une phrase ou une réponse tient largement dans 1 Mo


def dossier_execution() -> Path:
    """Le dossier d'exécution de l'utilisateur ($XDG_RUNTIME_DIR/jarvis), comme l'orbe (surfaces/bridge.py)."""
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "jarvis"


def chemin_prise() -> Path:
    """La prise du cerveau, servie par jarvis-core."""
    return dossier_execution() / "voix-pipecat.sock"


def chemin_commandes() -> Path:
    """Les commandes du raccourci (parler, dormir, etat), servies par le service de la voix."""
    return dossier_execution() / "voix-pipecat-commandes.sock"


def environnement_voix() -> Path:
    """L'environnement Python du service de la voix (Pipecat), hors du dépôt."""
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "jarvis" / "venv-voix"


def encoder(paquet: dict[str, Any]) -> bytes:
    return (json.dumps(paquet, ensure_ascii=False) + "\n").encode("utf-8")


def decoder(ligne: bytes | str) -> dict[str, Any] | None:
    """Un paquet, ou None si la ligne n'en est pas un (ligne vide, JSON cassé, pas un objet, sans type)."""
    try:
        paquet = json.loads(ligne)
    except (TypeError, ValueError):
        return None
    if not isinstance(paquet, dict) or not isinstance(paquet.get("type"), str):
        return None
    return paquet


def locuteur_en_paquet(verdict: Any) -> dict[str, Any]:
    """Le verdict de voice/speaker_id.py → ce qui voyage (jamais l'empreinte ni les scores des autres profils)."""
    return {
        "status": str(getattr(verdict, "status", "inactif")),
        "name": str(getattr(verdict, "name", "")),
        "score": round(float(getattr(verdict, "score", 0.0)), 3),
        "owner": bool(getattr(verdict, "owner", False)),
        "adult": bool(getattr(verdict, "adult", False)),
    }


def timbre_du_paquet(brut: Any) -> dict[str, str]:
    """Le timbre reçu, nettoyé ; absent ou illisible : la voix habituelle de Jarvis, en français."""
    d = brut if isinstance(brut, dict) else {}
    voix = str(d.get("voix") or "")
    return {
        "qui": str(d.get("qui") or "jarvis")[:40],
        "voix": voix if voix.isalnum() else "",  # il entre dans une adresse : lettres et chiffres seulement
        "langue": "en" if d.get("langue") == "en" else "fr",
    }


def locuteur_du_paquet(brut: Any) -> dict[str, Any] | None:
    """Le verdict reçu, nettoyé (champs connus seulement, types forcés), ou None s'il est absent ou illisible."""
    if not isinstance(brut, dict) or not isinstance(brut.get("status"), str):
        return None
    try:
        return {
            "status": brut["status"][:20],
            "name": str(brut.get("name") or "")[:60],
            "score": float(brut.get("score") or 0.0),
            "owner": bool(brut.get("owner")),
            "adult": bool(brut.get("adult")),
        }
    except (TypeError, ValueError):
        return None
