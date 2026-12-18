"""La chaîne unique : message entrant → identité et rôle → origine → cerveau → réponse sortante (étape 8c).

    entrer(message)              l'origine du tour, fixée à l'entrée (garde unique) et la distance signalée à `critique`
    await recevoir(message, cerveau)   la chaîne entière, pour un canal texte qui attend une réponse texte

`entrer` remplace la paire `critique.signaler_distant(...)` + `garde.fixer_origine(...)` recopiée à chaque porte
(messageries, téléphone, tablette, passerelle, satellites, interface, clavier, voix) : mêmes appels, dans le même ordre,
avec les mêmes sources en clair. Rien n'y est plus permissif qu'avant : une origine inconnue reste DISTANT (garde), une
porte hors de la maison signale la distance, et aucune ne peut se dire VOIX ou LOCAL sans le poser explicitement.

Le cerveau reste celui du canal (le tour du téléphone du DesktopAgent pour les messageries et le téléphone) : la chaîne
ne le remplace pas, elle le précède. Ce qui reste propre à chaque canal (mise en forme, découpage, boutons d'accord,
attente « en train d'écrire », un tour distant à la fois) reste dans son adaptateur.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from jarvis_core.socle.securite import garde

from .message import Message, Reponse

logger = logging.getLogger("jarvis.canaux")

Cerveau = Callable[[str], Awaitable[str]]


def origine(message: Message) -> str:
    """L'origine du message pour la garde : celle posée par l'adaptateur, sinon celle de son canal (inconnu : DISTANT)."""
    if message.origine:
        return message.origine if message.origine in garde.ORIGINES else garde.DISTANT
    return garde.origine_de(message.canal)


def signale_distance(message: Message) -> bool:
    """La distance est-elle signalée à `critique` ? Par défaut, oui pour tout ce qui ne vient pas de la maison."""
    if message.signaler is not None:
        return message.signaler
    return origine(message) not in garde.SUR_PLACE


def source(message: Message) -> str:
    return message.source or message.canal


def entrer(message: Message) -> str:
    """À l'ENTRÉE d'un tour, par le code qui reçoit la demande (jamais par le modèle). → l'origine fixée."""
    from jarvis_core.socle.securite import critique

    orig = origine(message)
    if signale_distance(message):
        critique.signaler_distant(source(message))
    garde.fixer_origine(orig, source(message))
    return orig


def role(message: Message) -> str | None:
    """Le rôle du foyer de l'expéditeur, ou None s'il n'est pas reconnu (la chaîne s'arrête là)."""
    if not message.identite.verifiee:
        return None
    if message.identite.role:
        return message.identite.role
    from jarvis_core.agents import roles

    return roles.role_courant()


async def recevoir(message: Message, cerveau: Cerveau, *, entree: bool = True) -> Reponse:
    """La chaîne entière. `entree=False` : le cerveau fixe lui-même l'origine (le tour du téléphone le fait après son
    contrôle « je suis occupé », pour ne pas toucher au tour en cours à la maison). Une panne du cerveau remonte au
    canal, qui a sa propre phrase d'excuse."""
    qui = role(message)
    if qui is None:
        logger.info("%s · expéditeur non reconnu : rien n'est transmis au cerveau", message.canal)
        return Reponse("", garde.DISTANT, "", traitee=False)
    orig = entrer(message) if entree else origine(message)
    texte = await cerveau(message.texte)
    return Reponse(texte, orig, qui)
