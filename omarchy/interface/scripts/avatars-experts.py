"""Copie réduite des avatars des experts vers public/experts/<id>.png (≤ 256 px de haut, PNG transparent).

Lancé avant la construction (`prebuild`, `predev`). Les fichiers produits sont ignorés par git : la source reste
core/jarvis_core/agents/experts/<id>/avatar.png. Un avatar absent ou illisible est simplement sauté (la carte de
l'expert montre alors ses initiales).
"""
from __future__ import annotations

import sys
from pathlib import Path

HAUTEUR = 256
ICI = Path(__file__).resolve().parent.parent
SOURCE = ICI.parent.parent / "core" / "jarvis_core" / "agents" / "experts"
SORTIE = ICI / "public" / "experts"
# Les personas (core/data/personas/<clé>/avatar.png) et Jarvis lui-même (core/data/jarvis/avatar.png), même traitement.
SOURCES = ((SOURCE, SORTIE), (ICI.parent.parent / "core" / "data" / "personas", ICI / "public" / "personas"))
JARVIS = (ICI.parent.parent / "core" / "data" / "jarvis" / "avatar.png", ICI / "public" / "jarvis.png")


def main() -> int:
    try:
        from PIL import Image
    except ImportError:
        print("avatars-experts : Pillow absent, avatars sautés (lancer avec le Python du Core)")
        return 0
    n = 0
    travail = [(a, sortie / f"{a.parent.name}.png") for source, sortie in SOURCES for a in sorted(source.glob("*/avatar.png"))]
    if JARVIS[0].is_file():
        travail.append(JARVIS)
    for avatar, cible in travail:
        try:
            cible.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(avatar) as im:
                im = im.convert("RGBA")
                if im.height > HAUTEUR:
                    im = im.resize((max(1, round(im.width * HAUTEUR / im.height)), HAUTEUR), Image.LANCZOS)
                im.save(cible, optimize=True)
                n += 1
        except Exception as e:  # noqa: BLE001
            print(f"avatars : {avatar} sauté ({e})")
    print(f"avatars : {n} avatars -> public/experts/, public/personas/, public/jarvis.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
