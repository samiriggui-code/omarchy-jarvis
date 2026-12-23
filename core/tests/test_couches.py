"""Les règles d'import entre les couches du Core (AGENTS.md §2), lues dans le code par l'AST :

    socle ← connexions ← modules · agents · automatisation · memoire · mesure · canaux ← boucle · surfaces

- `socle` n'importe que `socle`, `connexions` que `socle` et `connexions` (ni le haut, ni l'ancien monde) ;
- le milieu n'importe jamais `boucle` ni `surfaces` ;
- les écarts d'aujourd'hui sont nommés dans EXCEPTIONS (fichier → couches importées) : tout nouvel écart échoue, et
  une exception devenue inutile aussi (pour qu'on la retire de la liste).
"""

from __future__ import annotations

import ast
from pathlib import Path

PAQUET = Path(__file__).resolve().parents[1] / "jarvis_core"

RANGS = {
    "socle": 0,
    "connexions": 1,
    "modules": 2,
    "agents": 2,
    "automatisation": 2,
    "memoire": 2,
    "mesure": 2,
    "canaux": 2,
    "greffons": 2,
    "boucle": 3,
    "surfaces": 3,
}

# Les écarts existants (17 nov. 2026), à résorber en rangeant le code ; jamais à allonger sans raison écrite.
EXCEPTIONS: dict[str, frozenset[str]] = {
    # un client repris tel quel, qui note sa consommation
    "connexions/cursor/client.py": frozenset({"usage"}),
    # les outils de soi et du téléphone lisent les réglages et le pont exposés par surfaces/
    "modules/corps/soi/parametres_tools.py": frozenset({"surfaces"}),
    "modules/corps/soi/self_tools.py": frozenset({"surfaces"}),
    "modules/satellites/android/tablette.py": frozenset({"boucle", "surfaces"}),
    "modules/satellites/android/telephone_maison.py": frozenset({"surfaces"}),
    # le socle s'appuie encore sur l'ancien monde (brain/, auth/, voice/…) et, pour le cerveau, sur tout le reste
    "socle/langue/locale.py": frozenset({"brain"}),
    "socle/moteur/agent_sdk.py": frozenset({"agents", "boucle", "brain", "connexions", "memoire", "modules", "usage"}),
    "socle/moteur/competence.py": frozenset({"brain"}),
    "socle/moteur/moteur.py": frozenset({"brain", "surfaces"}),
    # la relève (sortie de moteur.py) nomme un outil comme le cerveau, par son serveur MCP (brain/omarchy_tools)
    "socle/moteur/releve.py": frozenset({"brain"}),
    "socle/moteur/providers.py":frozenset({"brain", "modules", "personality", "usage"}),
    "socle/registre/modules.py": frozenset({"brain"}),
    "socle/securite/critique.py": frozenset({"auth"}),
    "socle/securite/garde.py": frozenset({"brain"}),
    "socle/securite/owner_gate.py": frozenset({"brain"}),
    "socle/securite/privacy.py": frozenset({"brain", "modules"}),
    "socle/securite/pwgate.py": frozenset({"brain"}),
    "socle/util/_proc.py": frozenset({"brain", "modules", "voice"}),
    "socle/util/workspaces.py": frozenset({"connexions"}),
}


def _interdit(source: str, cible: str) -> bool:
    rang, r_cible = RANGS[source], RANGS.get(cible)
    if rang <= 1:  # socle et connexions : rien au-dessus, rien de l'ancien monde
        return r_cible is None or r_cible > rang
    return r_cible is not None and r_cible > rang


def _imports(f: Path) -> set[str]:
    sortie: set[str] = set()
    for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
            sortie.add(n.module)
        elif isinstance(n, ast.Import):
            sortie.update(a.name for a in n.names)
    return {m.split(".")[1] for m in sortie if m.startswith("jarvis_core.") and m.count(".") >= 1}


def ecarts() -> dict[str, set[str]]:
    trouves: dict[str, set[str]] = {}
    for f in sorted(PAQUET.rglob("*.py")):
        rel = f.relative_to(PAQUET)
        if len(rel.parts) < 2 or rel.parts[0] not in RANGS or "tests" in rel.parts or f.name.startswith("_smoke"):
            continue
        mauvais = {c for c in _imports(f) if c != rel.parts[0] and _interdit(rel.parts[0], c)}
        if mauvais:
            trouves[rel.as_posix()] = mauvais
    return trouves


def test_aucun_nouvel_ecart() -> None:
    nouveaux = {f: sorted(c - EXCEPTIONS.get(f, frozenset())) for f, c in ecarts().items()}
    nouveaux = {f: c for f, c in nouveaux.items() if c}
    assert not nouveaux, f"imports interdits (AGENTS.md §2) : {nouveaux}"


def test_exceptions_encore_utiles() -> None:
    trouves = ecarts()
    perimees = {f: sorted(c - trouves.get(f, set())) for f, c in EXCEPTIONS.items()}
    perimees = {f: c for f, c in perimees.items() if c}
    assert not perimees, f"exceptions devenues inutiles, à retirer d'EXCEPTIONS : {perimees}"


def test_la_regle_attrape_un_ecart() -> None:
    assert _interdit("socle", "modules") and _interdit("socle", "brain") and _interdit("connexions", "memoire")
    assert _interdit("memoire", "surfaces") and not _interdit("memoire", "modules")
    assert not _interdit("surfaces", "brain") and not _interdit("connexions", "socle")
