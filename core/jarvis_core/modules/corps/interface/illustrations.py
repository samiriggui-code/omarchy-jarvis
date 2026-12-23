"""Les illustrations : ce que Jarvis sait de lui-même, dessiné par Archify (21/12).

Depuis le service `dessin` (même jour), ce fichier n'est plus qu'un renvoi : les sujets, les arbres et le rendu vivent
dans `dessin/`. Il garde la forme d'avant (`SUJETS`, `fabriquer(sujet)`, `liste()`, `nom(sujet)`) pour ceux qui
l'appellent encore, et la commande :

    python -m jarvis_core.modules.corps.interface.illustrations <sujet> [<mode>]
"""
from __future__ import annotations

from typing import Any

from jarvis_core.modules.corps.interface import dessin
from jarvis_core.modules.corps.interface.dessin import ARCHIFY, DIAGRAMS, liste, nom  # noqa: F401 — la forme d'avant

SUJETS: dict[str, tuple[str, Any]] = {s: (f.quoi, f.donnees) for s, f in dessin.FOURNISSEURS.items()}


def fabriquer(sujet: str, mode: str = "") -> dict[str, Any]:
    """Fabrique (ou refait) l'illustration du sujet, pour celui qui parle. → {nom, titre, noeuds, secondes, …}."""
    return dessin.dessiner(sujet, mode)


if __name__ == "__main__":
    import sys

    from jarvis_core.agents import roles

    proprio = dessin.Demandeur(roles.PROPRIETAIRE)    # à la main, depuis le terminal du propriétaire
    args = sys.argv[1:]
    for s in ([args[0]] if args else list(SUJETS)):
        for m in ([args[1]] if len(args) > 1 else dessin.modes(s)):
            try:
                print(s, m, dessin.dessiner(s, m, proprio))
            except (ValueError, RuntimeError) as exc:
                print(s, m, "—", exc)
