"""Humour de Jarvis et de tous ses personnages : de l'ironie bien dosée, jamais une blague à chaque phrase.

Réglage dans ~/.config/jarvis/humour.json : off · rare · dose (défaut) · joueur. À chaque demande, le Core décide
si une pointe est PERMISE ce tour-ci (écart minimum entre deux blagues + un peu de hasard) et le glisse au cerveau :
le dosage ne dépend donc pas de la bonne volonté du modèle. Le propriétaire est la cible préférée (lui-même l'a
demandé) ; jamais un enfant, jamais un sujet grave.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

FILE = Path.home() / ".config/jarvis/humour.json"
LEVELS = {            # écart minimal (en demandes) entre deux pointes, probabilité quand l'écart est atteint
    "off": (10**9, 0.0), "rare": (9, 0.55), "dose": (5, 0.6), "joueur": (3, 0.7),
}
_since = {"n": 3}      # demandes depuis la dernière pointe (on démarre pas trop tôt)


def get() -> str:
    try:
        v = str(json.loads(FILE.read_text(encoding="utf-8")).get("niveau") or "dose")
    except (OSError, ValueError):
        v = "dose"
    return v if v in LEVELS else "dose"


def set(level: str) -> None:  # noqa: A001
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({"niveau": level}), encoding="utf-8")


def hint(child: bool = False, serious: bool = False) -> str:
    """Consigne à ajouter à CETTE demande ('' = pas de blague ce tour)."""
    gap, prob = LEVELS[get()]
    _since["n"] += 1
    if serious or _since["n"] < gap or random.random() > prob:
        return ""
    _since["n"] = 0
    if child:
        return ("[HUMOUR : ce tour, un brin de fantaisie douce et joueuse est permis (une phrase, jamais de moquerie envers "
                "l'enfant) ; sinon, reste simple.]\n")
    return ("[HUMOUR : ce tour tu PEUX glisser UNE seule pointe d'ironie ou d'autodérision — courte, sèche, naturelle, "
            "qui porte UNIQUEMENT sur tes capacités et ton existence d'assistant (tu es surmené, bluffé, dépassé par ce qu'on te "
            "fait faire) ou sur %OWNER% et son projet de vrai JARVIS ; JAMAIS un jeu de mots sur le sujet de la conversation "
            "(un objet, un jeu, un plat, un coffre, des lingots…) : si la blague ne parle pas de toi, de tes capacités ou de "
            "%OWNER%, ne la fais pas ; "
            "jamais sur un enfant ni sur un proche, et jamais si le sujet est grave (sécurité, argent, santé, alerte, erreur "
            "à corriger). Pas de blague forcée : si rien ne vient, n'en fais pas.]\n")
