"""Chaque réglage `JARVIS_*` lu par le Core est déclaré (étape 5B du chantier « Jarvis structuré »).

Analyse statique (AST) du code de `core/jarvis_core/` (hors archives et tests) et des scripts Python de
`omarchy/bin/` (lancés par le Core ou à côté de lui) : un nom compte comme lu quand il est
passé en texte littéral à `os.environ.get`, `os.getenv`, `os.environ[...]`, `... in os.environ`,
`os.environ.setdefault`, ou à une fonction qui lit l'environnement avec son premier paramètre (`lire_float`,
`_env_float`, `_reglage`… : reconnues d'elles-mêmes, sans liste à tenir).

Un nom lu doit être, au choix :
- dans le schéma de `socle/config/config.py` (un vrai réglage : la page Paramètres le montre) ;
- dans `config.TECHNIQUES` (variable technique déjà déclarée, avec sa raison) ;
- un secret de `socle/config/secrets.py` ;
- dans `EXCEPTIONS` ci-dessous, avec sa raison.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

CORE = Path(__file__).resolve().parents[2]
PAQUET = CORE / "jarvis_core"
SCRIPTS = CORE.parent / "omarchy/bin"
sys.path.insert(0, str(CORE))

from jarvis_core.socle.config import config as C  # noqa: E402
from jarvis_core.socle.config import secrets as S  # noqa: E402

# Lus par le code, mais pas des réglages : rien à montrer dans Paramètres. Chaque entrée dit pourquoi.
EXCEPTIONS: dict[str, str] = {
    # Le superviseur tourne en root par sudo, hors du Core : jarvis.toml ne s'applique jamais à son environnement.
    "JARVIS_SUPERVISEUR_CLE": "clé de signature du superviseur (défaut /etc/jarvis/superviseur.key ; tests)",
    "JARVIS_SUPERVISEUR_MEMOIRE": "dossier où le superviseur consigne ses décisions (défaut ~/.local/share/jarvis/journal/decisions ; tests)",
}


def _fichiers() -> Iterator[Path]:
    for p in sorted(PAQUET.rglob("*.py")):
        rel = p.relative_to(PAQUET).parts
        if rel[0] == "archives" or "tests" in rel or p.name.startswith("_smoke") or p.name == "tests.py":
            continue
        yield p
    for p in sorted(SCRIPTS.iterdir()):
        if p.is_file() and "python" in p.read_text(encoding="utf-8", errors="replace").partition("\n")[0]:
            yield p


def _est_environ(n: ast.AST) -> bool:
    """`os.environ` ou `environ` (importé de os)."""
    return (
        isinstance(n, ast.Attribute) and n.attr == "environ" and isinstance(n.value, ast.Name) and n.value.id == "os"
    ) or (isinstance(n, ast.Name) and n.id == "environ")


def _lit_env(n: ast.Call) -> bool:
    """`os.environ.get(...)`, `os.environ.setdefault(...)`, `os.getenv(...)`."""
    f = n.func
    if isinstance(f, ast.Attribute) and f.attr in ("get", "setdefault") and _est_environ(f.value):
        return True
    return (
        isinstance(f, ast.Attribute) and f.attr == "getenv" and isinstance(f.value, ast.Name) and f.value.id == "os"
    ) or (isinstance(f, ast.Name) and f.id == "getenv")


def _nom_appele(n: ast.Call) -> str:
    return n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id if isinstance(n.func, ast.Name) else ""


def _texte(n: ast.AST) -> str | None:
    return n.value if isinstance(n, ast.Constant) and isinstance(n.value, str) else None


def _helpers(arbres: list[ast.Module]) -> set[str]:
    """Les fonctions qui lisent l'environnement avec leur premier paramètre (`def _f(nom, defaut): os.environ.get(nom)`)."""
    noms: set[str] = set()
    for arbre in arbres:
        for f in ast.walk(arbre):
            if not isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef) or not f.args.args:
                continue
            p = f.args.args[0].arg
            for n in ast.walk(f):
                arg = (
                    n.args[0]
                    if isinstance(n, ast.Call) and _lit_env(n) and n.args
                    else n.slice
                    if isinstance(n, ast.Subscript) and _est_environ(n.value)
                    else None
                )
                if isinstance(arg, ast.Name) and arg.id == p:
                    noms.add(f.name)
    for arbre in arbres:  # `from … import lire_entier as _env_int` : l'alias lit aussi
        for n in ast.walk(arbre):
            if isinstance(n, ast.ImportFrom):
                noms |= {a.asname for a in n.names if a.asname and a.name in noms}
    return noms


def noms_lus() -> dict[str, list[str]]:
    """{nom JARVIS_* lu : [fichier:ligne, …]}."""
    arbres = {p: ast.parse(p.read_text(encoding="utf-8")) for p in _fichiers()}
    helpers = _helpers(list(arbres.values()))
    lus: dict[str, list[str]] = {}
    for p, arbre in arbres.items():
        for n in ast.walk(arbre):
            nom = None
            if isinstance(n, ast.Call) and n.args and (_lit_env(n) or _nom_appele(n) in helpers):
                nom = _texte(n.args[0])
            elif isinstance(n, ast.Subscript) and _est_environ(n.value) and isinstance(n.ctx, ast.Load):
                nom = _texte(n.slice)
            elif (
                isinstance(n, ast.Compare)
                and any(isinstance(o, ast.In | ast.NotIn) for o in n.ops)
                and any(_est_environ(c) for c in n.comparators)
            ):
                nom = _texte(n.left)
            if nom and nom.startswith("JARVIS_"):
                lus.setdefault(nom, []).append(f"{p.relative_to(CORE.parent)}:{getattr(n, 'lineno', 0)}")
    return lus


def test_analyse_trouve_les_lectures() -> None:
    """L'analyse voit bien les lectures connues (sinon le test suivant ne prouverait rien)."""
    lus = noms_lus()
    assert "JARVIS_FIL_SESSION_IDLE" in lus  # lire_entier, par l'alias _env_int de brain/fil.py
    assert "JARVIS_END_SILENCE" in lus  # lire_float, par l'alias _env_float de boucle/fin_de_parole.py
    assert "JARVIS_DIALOGUE_SILENCE_S" in lus  # alias _f de brain/ai_dialogue.py
    assert "JARVIS_BT_HEADSET" in lus  # script omarchy/bin/jarvis-audio
    assert "JARVIS_ALERTE_TEMP" in lus  # helper local reconnu de lui-même (brain/sante._env_float)
    assert len(lus) > 200


def test_chaque_reglage_lu_est_declare() -> None:
    connus = {r.env for r in C.SCHEMA} | set(C.TECHNIQUES) | set(S.NOMS) | set(S.ALIAS) | set(EXCEPTIONS)
    manquants = {nom: ou for nom, ou in noms_lus().items() if nom not in connus}
    detail = "\n".join(f"  {nom} : {', '.join(ou[:3])}" for nom, ou in sorted(manquants.items()))
    assert not manquants, f"réglages lus mais déclarés nulle part (schéma de config.py ou EXCEPTIONS) :\n{detail}"


def test_exceptions_utiles() -> None:
    """Une exception qui n'est plus lue, ou qui est entrée au schéma, sort de la liste."""
    lus = noms_lus()
    schema = {r.env for r in C.SCHEMA} | set(C.TECHNIQUES)
    assert not [n for n in EXCEPTIONS if n not in lus or n in schema]
