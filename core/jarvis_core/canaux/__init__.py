"""Les canaux de Jarvis (étape 8c du chantier « Jarvis structuré ») : une seule chaîne pour tout message entrant.

    message.py      Message, Identite, Reponse (des données)
    chaine.py       entrer(message) et recevoir(message, cerveau) : identité et rôle → origine → cerveau → réponse
    adaptateurs.py  une fonction par porte (messageries, téléphone, tablette, passerelle, satellite, HUD, clavier, voix)

Les transports eux-mêmes (connexion à Telegram ou Discord, page du téléphone, websocket de la tablette, HTTP du Pi)
restent là où ils sont ; ils construisent un message et le passent à la chaîne. Léger à l'import.
"""

from __future__ import annotations

from . import adaptateurs
from .chaine import Cerveau, entrer, origine, recevoir, role
from .message import Identite, Message, Reponse

__all__ = ["Cerveau", "Identite", "Message", "Reponse", "adaptateurs", "entrer", "origine", "recevoir", "role"]
