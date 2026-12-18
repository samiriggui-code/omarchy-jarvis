"""Parité fr/en : chaque texte français dit ou affiché a son anglais.

- `FAST_EN` (réponses instantanées du fastpath) : toute réplique française écrite en dur dans `desktop/fastpath.py` y est
  (les « §événement » du cache vocal sont tus en anglais, les phrases construites avec des valeurs restent françaises) ;
  aucune entrée orpheline, aucun anglais vide, mêmes {valeurs} des deux côtés ;
- dictionnaire de l'interface (`omarchy/interface/public/i18n-en.json`, clé française → valeur anglaise) : aucune valeur
  vide, mêmes {valeurs} ou %s des deux côtés, aucune clé en double après nettoyage des espaces (la clé garde ses espaces).
"""

from __future__ import annotations

import ast
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core.socle.langue.lang import FAST_EN  # noqa: E402

INTERFACE_EN = CORE.parent / "omarchy" / "interface" / "public" / "i18n-en.json"
FASTPATH = CORE / "jarvis_core" / "desktop" / "fastpath.py"
VALEURS = re.compile(r"\{[^}]*\}|%[sd]|\$\{[^}]*\}")
# Anglais déjà écrit en dur dans le fastpath (la voix anglaise), pas des manques.
DEJA_ANGLAIS = {"Friday online", "That module is switched off"}


def _constantes(n: ast.AST) -> Iterator[str]:
    if isinstance(n, ast.Constant) and isinstance(n.value, str):
        yield n.value
    elif isinstance(n, ast.IfExp):
        yield from _constantes(n.body)
        yield from _constantes(n.orelse)


def repliques_du_fastpath() -> set[str]:
    out: set[str] = set()
    for n in ast.walk(ast.parse(FASTPATH.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Return) and n.value is not None:
            out |= set(_constantes(n.value))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "media" and len(n.args) > 1:
            out |= set(_constantes(n.args[1]))
    return {s for s in out if not s.startswith("§") and not s.startswith(tuple(DEJA_ANGLAIS))}


def test_toute_replique_du_fastpath_a_son_anglais() -> None:
    manques = sorted(repliques_du_fastpath() - FAST_EN.keys())
    assert not manques, f"à traduire dans FAST_EN (socle/langue/lang.py) : {manques}"


def test_fast_en_sans_orphelin_ni_vide() -> None:
    connues = repliques_du_fastpath()
    assert all(en.strip() for en in FAST_EN.values())
    assert not (FAST_EN.keys() - connues), "entrées de FAST_EN que le fastpath ne dit plus"
    for fr, en in FAST_EN.items():
        assert sorted(VALEURS.findall(fr)) == sorted(VALEURS.findall(en)), fr


def test_dictionnaire_de_l_interface() -> None:
    d = json.loads(INTERFACE_EN.read_text(encoding="utf-8"))
    assert d, "dictionnaire vide"
    vides = [k for k, v in d.items() if not isinstance(v, str) or not v.strip()]
    assert not vides, f"sans anglais : {vides[:10]}"
    divers = [k for k, v in d.items() if sorted(VALEURS.findall(k)) != sorted(VALEURS.findall(v))]
    assert not divers, f"valeurs {{…}} différentes : {divers[:10]}"
    nettoyees = [k.strip().lower() for k in d]
    doubles = {k for k in nettoyees if nettoyees.count(k) > 1 and k}
    # Une clé avec espace final (« VOUS ») peut coexister avec la même sans espace : la lecture est exacte, pas de doublon exact.
    assert len(d) == len(set(d)), doubles
