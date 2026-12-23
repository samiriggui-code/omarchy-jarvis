"""Les routes `/greffons` du port des réglages (8772), pour la rubrique Greffons de Paramètres.

  GET  /greffons                      le catalogue et l'état de chaque greffon
  GET  /greffons/<nom>                le détail : texte du SKILL.md installé, fichiers gardés, ou outils permis du MCP
  POST /greffons/<nom>/installer      {}
  POST /greffons/<nom>/connecter      {}   MCP http : l'OAuth (le navigateur s'ouvre)
  POST /greffons/<nom>/tester         {}   MCP : la sonde ; compétence : empreintes et lien
  POST /greffons/<nom>/desinstaller   {"oublier_compte": false}
  POST /greffons/<nom>                {"actif": true|false} ; 409 {"accord": "en attente", "question"} si samir doit
                                      dire « oui »

Les contrôles d'accès (origine, jeton des écritures) sont ceux de `reglages_http.py`.
"""

from __future__ import annotations

import re
from typing import Any

_NOM = r"[a-z][a-z0-9-]{0,39}"
_DETAIL = re.compile(rf"/greffons/({_NOM})")
_ACTION = re.compile(rf"/greffons/({_NOM})/(installer|connecter|tester|desinstaller)")


def lire(chemin: str) -> tuple[int, dict[str, Any]] | None:
    from jarvis_core.greffons import etat

    if chemin == "/greffons":
        return 200, etat.vue()
    if m := _DETAIL.fullmatch(chemin):
        d = etat.detail(m.group(1))
        return (200, d) if d is not None else (404, {"erreur": "greffon inconnu"})
    return None


def ecrire(chemin: str, corps: dict[str, Any]) -> tuple[int, dict[str, Any]] | None:
    from jarvis_core.greffons import etat

    if m := _ACTION.fullmatch(chemin):
        return etat.agir(m.group(1), m.group(2), corps)
    if m := _DETAIL.fullmatch(chemin):
        return etat.agir(m.group(1), "basculer", corps)
    return None


__all__ = ["ecrire", "lire"]
