"""Ce qui entre et ce qui sort de la chaîne des canaux (étape 8c) : un message, l'identité de qui l'envoie, la réponse.

Rien n'est lu ni décidé ici : ce sont des données. Le transport (Telegram, Tailscale, jeton de la passerelle, session
locale…) a DÉJÀ reconnu l'expéditeur quand il construit le message ; il le dit dans `Identite`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from jarvis_core.agents import roles


@dataclass(frozen=True)
class Identite:
    """Qui envoie, tel que le transport l'a reconnu. Jamais l'identifiant lui-même (ni numéro, ni id, ni adresse)."""

    verifiee: bool = True  # faux : le transport n'a pas reconnu l'expéditeur, la chaîne ne va pas plus loin
    role: str = ""  # un rôle du foyer (agents/roles.py) ; vide : celui de la voix en ce moment (`roles.role_courant`)
    preuve: str = ""  # comment il a été reconnu (« identifiant du propriétaire », « Tailscale »…), pour le journal


PROPRIETAIRE = Identite(True, roles.PROPRIETAIRE)
SUR_PLACE = Identite(True, "")  # voix, clavier, interface : le rôle est celui que la voix reconnaît


@dataclass(frozen=True)
class Message:
    """Un message entrant, quel que soit le canal."""

    canal: str  # telegram, discord, telephone, tablette, satellite, passerelle, hud, clavier, voix
    texte: str = ""
    source: str = ""  # en clair, pour la garde et ses refus (« Telegram », « téléphone », « session Claude x »)
    identite: Identite = field(default=PROPRIETAIRE)
    origine: str = ""  # une origine de la garde, posée par l'adaptateur ; vide : `garde.origine_de(canal)`
    signaler: bool | None = None  # distance signalée à `critique` ; None : oui hors de la maison (ni voix ni local)


@dataclass(frozen=True)
class Reponse:
    """Ce que la chaîne rend au canal, qui le met en forme et l'envoie."""

    texte: str
    origine: str
    role: str
    traitee: bool = True  # faux : refusé avant le cerveau (expéditeur non reconnu), rien n'est à envoyer
