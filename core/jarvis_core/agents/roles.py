"""Les rôles du foyer (décision E11) : propriétaire, adulte, enfant, invité — et l'autre IA. Simple REGROUPEMENT de ce qui
existe déjà ; rien n'est branché dessus, aucune décision de la garde ne change.

Ce qui existe (et reste la source) :
  - la voix (`voice/speaker_id.py`) : profil enrôlé avec `role` adulte | enfant et `owner` ; verdict « connu »,
    « ambigu », « inconnu », « ia », « trop_court », « erreur », « inactif » (fonction coupée : comportement d'avant) ;
  - le verrou enfant (`socle/util/_proc._child`) : voix d'enfant reconnue, sinon personnage actif de moins de 13 ans,
    ou dialogue avec une autre IA ; c'est lui que la garde lit (`garde.Etat.enfant`) ;
  - le visage (`socle/securite/critique`) : le propriétaire reconnu depuis moins de 60 s, exigé pour le critique ;
  - les comptes du HUD (`auth/models.Role`) : ADMIN, USER, CHILD, GUEST et leurs permissions (`ROLE_PERMISSIONS`).

Ce qui manque encore pour E11 (non fait ici, sans réécrire l'auth) : le jeton par appareil (tablette, téléphone), un
rôle « invité » enregistré (aujourd'hui : toute voix non reconnue), et la lecture du rôle par la garde (elle ne connaît
qu'enfant / pas enfant).
"""

from __future__ import annotations

from typing import Any

PROPRIETAIRE, ADULTE, ENFANT, INVITE, IA = "proprietaire", "adulte", "enfant", "invite", "ia"
ROLES = (PROPRIETAIRE, ADULTE, ENFANT, INVITE, IA)  # du plus au moins de droits

LIBELLES = {
    PROPRIETAIRE: "Propriétaire",
    ADULTE: "Adulte du foyer",
    ENFANT: "Enfant",
    INVITE: "Invité",
    IA: "Autre IA",
}

# Les comptes du HUD (auth/models.Role, valeurs) → rôle du foyer.
_COMPTES = {"ADMIN": PROPRIETAIRE, "USER": ADULTE, "CHILD": ENFANT, "GUEST": INVITE}


def depuis_voix(statut: str, *, owner: bool = False, adulte: bool = False) -> str:
    """Le verdict de la voix (`speaker_id.Verdict` : status, owner, adult) → rôle. « inactif » : la fonction est coupée,
    Jarvis se comporte comme avant (le propriétaire) ; tout ce qui n'est pas reconnu est un invité."""
    if statut == "connu":
        return PROPRIETAIRE if owner else ADULTE if adulte else ENFANT
    if statut == "ia":
        return IA
    if statut == "inactif":
        return PROPRIETAIRE
    return INVITE


def depuis_compte(role: Any) -> str:
    """Un rôle de compte du HUD (`auth.models.Role` ou sa valeur) → rôle du foyer ; inconnu : invité."""
    return _COMPTES.get(str(getattr(role, "value", role)).upper(), INVITE)


def role_courant() -> str:
    """Le rôle de qui parle en ce moment, depuis la voix ; le verrou enfant (`_child`, le même que la garde) l'emporte.
    En cas de doute : invité."""
    try:
        from jarvis_core.socle.util import _proc
        from jarvis_core.voice import speaker_id

        v = speaker_id.last()
        if _proc._child():
            return IA if v.status == "ia" else ENFANT
        return depuis_voix(v.status, owner=bool(v.owner), adulte=bool(v.adult))
    except Exception:  # noqa: BLE001 — dans le doute, le rôle le plus prudent parmi les humains
        return INVITE
