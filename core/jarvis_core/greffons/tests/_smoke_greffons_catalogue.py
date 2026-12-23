"""Greffons, tâche 3 : le catalogue (deux fiches réelles valides ; chaque fiche fautive écartée, avec son erreur).

    cd core && .venv/bin/python -m jarvis_core.tests greffons_catalogue
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-greffons-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")

from jarvis_core.connexions.mcp import client  # noqa: E402
from jarvis_core.greffons import catalogue  # noqa: E402

BON = 'sorte = "competence"\ntitre = "T"\ndescription = "D"\ndepot = "https://exemple.fr/x"\n' \
      'commit = "' + "a" * 40 + '"\ngarder = ["SKILL.md"]\n'


def test_vrai_catalogue_sans_erreur() -> None:
    fiches, erreurs = catalogue.charger()
    assert erreurs == [], erreurs
    assert {f.nom for f in fiches} == {"relecture-code", "notion"}
    notion = catalogue.fiche("notion")
    assert notion is not None and notion.mcp in {s.nom for s in client.catalogue()[0]}
    relecture = catalogue.fiche("relecture-code")
    assert relecture is not None and len(relecture.commit) == 40
    assert not any(g.startswith("scripts") for g in relecture.garder)


def test_fiches_fautives_ecartees() -> None:
    fautives = [
        f'nom = "court"\n{BON}'.replace("a" * 40, "abc1234"),
        f'nom = "scripts"\n{BON}'.replace('["SKILL.md"]', '["SKILL.md", "scripts/"]'),
        f'nom = "remonte"\n{BON}'.replace('["SKILL.md"]', '["../x"]'),
        'nom = "inconnu"\nsorte = "mcp"\ntitre = "T"\ndescription = "D"\nmcp = "nexiste-pas"\n',
        f'nom = "sorte"\n{BON}'.replace('"competence"', '"plugin"'),
        f'nom = "cle"\n{BON}autre = 1\n',
        f'nom = "double"\n{BON}',
        f'nom = "double"\n{BON}',
    ]
    chemin = TMP / "catalogue.toml"
    chemin.write_text("".join(f"[[greffon]]\n{f}\n" for f in fautives), encoding="utf-8")
    fiches, erreurs = catalogue.charger(chemin)
    assert fiches == [] and len(erreurs) == 8, erreurs
    assert catalogue.fiche("court", chemin) is None


def test_catalogue_illisible() -> None:
    chemin = TMP / "casse.toml"
    chemin.write_text("[[greffon]\n", encoding="utf-8")
    fiches, erreurs = catalogue.charger(chemin)
    assert fiches == [] and len(erreurs) == 1


def main() -> None:
    print("greffons — catalogue")
    for nom, f in sorted(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
            print(f"  ✓ {nom[5:].replace('_', ' ')}")
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc}")
        sys.exit(1)
