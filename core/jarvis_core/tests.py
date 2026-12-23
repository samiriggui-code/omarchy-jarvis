"""Lancer les tests de Jarvis, où qu'ils soient rangés (4/11, repris de Cindy : les tests à côté du code).

Un test propre à un module vit dans son dossier (`modules/<destination>/<module>/tests/_smoke_<nom>.py`) ; les tests
transversaux restent à la racine du Core (`jarvis_core/_smoke_<nom>.py`). Ce lanceur les trouve par leur nom :

    cd core && .venv/bin/python -m jarvis_core.tests tablette            # un test (ou plusieurs : tablette pi)
    cd core && .venv/bin/python -m jarvis_core.tests --liste             # où est rangé chacun
    cd core && .venv/bin/python -m jarvis_core.tests --lies              # ceux liés aux fichiers modifiés (git)
    cd core && .venv/bin/python -m jarvis_core.tests --tout [-j 4]       # tous, en parallèle, avec le bilan

Les tests archivés (core/archives/tests-avant-omarchy/) ne sont jamais lancés.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import functools
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PAQUET = Path(__file__).resolve().parent              # core/jarvis_core
CORE = PAQUET.parent
DEPOT = CORE.parent
DELAI_S = 120


def tous() -> dict[str, str]:
    """{nom: module pointé} de chaque test actif."""
    trouves: dict[str, str] = {}
    for p in sorted(PAQUET.rglob("_smoke_*.py")):
        if "__pycache__" in p.parts:
            continue
        rel = p.relative_to(CORE).with_suffix("")
        nom = p.stem[len("_smoke_"):]
        if p.parent.name == "auth":                    # les tests du paquet auth gardent leur nom complet
            nom = f"auth.{nom}"
        trouves[nom] = ".".join(rel.parts)
    return trouves


def lies(trouves: dict[str, str]) -> list[str]:
    """Les tests liés aux fichiers modifiés (non commités ou pas encore poussés sur la branche) : ceux du dossier du
    module touché, et ceux qui nomment le fichier touché."""
    sortie = subprocess.run(["git", "status", "--porcelain"], cwd=DEPOT, capture_output=True, text=True).stdout
    changes = [l[3:].split(" -> ")[-1] for l in sortie.splitlines() if l[3:].startswith("core/jarvis_core/")]
    choisis: set[str] = set()
    for c in changes:
        chemin = DEPOT / c
        if chemin.name.startswith("_smoke_"):
            choisis.update(n for n, m in trouves.items() if m.endswith(chemin.stem))
            continue
        parts = Path(c).parts
        if len(parts) > 4 and parts[2] == "modules":     # core/jarvis_core/modules/<dest>/<mod>/…
            prefixe = ".".join(("jarvis_core", "modules", parts[3], parts[4], "tests"))
            choisis.update(n for n, m in trouves.items() if m.startswith(prefixe))
        if len(parts) > 3 and parts[2] == "connexions":  # core/jarvis_core/connexions/<connexion>/…
            prefixe = ".".join(("jarvis_core", "connexions", parts[3], "tests"))
            choisis.update(n for n, m in trouves.items() if m.startswith(prefixe))
        tige = chemin.stem
        if tige not in ("__init__", "module"):
            for n, m in trouves.items():
                fichier = CORE / (m.replace(".", "/") + ".py")
                try:
                    if tige in fichier.read_text(encoding="utf-8"):
                        choisis.add(n)
                except OSError:
                    pass
    return sorted(choisis)


@functools.cache
def _env() -> dict[str, str]:
    """Les tests ont leur propre état : jamais le brief, la consommation, la mémoire ni les minuteries du vrai Jarvis."""
    d = tempfile.mkdtemp(prefix="jarvis-tests-etat-")
    os.mkdir(f"{d}/coffre")
    return {"JARVIS_ETAT": d, "JARVIS_OBSIDIAN_VAULT": f"{d}/coffre", "JARVIS_MEMOIRE_INDEX": f"{d}/memoire.sqlite3",
            "JARVIS_ROUTINES_UNITES": f"{d}/unites", **os.environ}


def lancer(module: str, *, capturer: bool) -> tuple[int, float, str]:
    t0 = time.monotonic()
    try:
        r = subprocess.run([sys.executable, "-m", module], cwd=CORE, capture_output=capturer, text=True, timeout=DELAI_S, env=_env())
        code, texte = r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        code, texte = 124, f"plus de {DELAI_S} s"
    return code, time.monotonic() - t0, texte


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Les tests de Jarvis, où qu'ils soient rangés.")
    ap.add_argument("noms", nargs="*", help="noms des tests (tablette, pi…)")
    ap.add_argument("--liste", action="store_true")
    ap.add_argument("--lies", action="store_true")
    ap.add_argument("--tout", action="store_true")
    ap.add_argument("-j", type=int, default=4, help="tests en parallèle (--tout, --lies)")
    a = ap.parse_args(argv)
    trouves = tous()
    if a.liste:
        for n, m in sorted(trouves.items()):
            print(f"{n:28} {m}")
        return 0
    if a.noms and not (a.tout or a.lies):
        inconnus = [n for n in a.noms if n.removeprefix("_smoke_") not in trouves]
        if inconnus:
            print(f"test inconnu : {', '.join(inconnus)} (--liste pour les voir)")
            return 2
        pire = 0
        for n in a.noms:
            code, _, _ = lancer(trouves[n.removeprefix("_smoke_")], capturer=False)
            pire = max(pire, code)
        return pire
    noms = sorted(trouves) if a.tout else lies(trouves) if a.lies else []
    if not noms:
        print("aucun test à lancer" + (" (rien de modifié qui en touche un)" if a.lies else " : un nom, --lies ou --tout"))
        return 0
    print(f"{len(noms)} tests, {a.j} à la fois")
    echecs: list[tuple[str, int, str]] = []
    with cf.ThreadPoolExecutor(a.j) as ex:
        futurs = {ex.submit(lancer, trouves[n], capturer=True): n for n in noms}
        for f in cf.as_completed(futurs):
            n = futurs[f]
            code, duree, texte = f.result()
            print(f"  {'OK ' if code == 0 else 'ÉCHEC'} {n:28} {duree:5.1f} s")
            if code:
                echecs.append((n, code, texte.strip().splitlines()[-1] if texte.strip() else ""))
    print(f"\n{len(noms) - len(echecs)} / {len(noms)} réussis")
    for n, code, der in echecs:
        print(f"  ÉCHEC {n} (code {code}) : {der[:160]}")
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
