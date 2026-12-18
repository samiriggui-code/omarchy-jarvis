"""Import initial de la base de connaissances « ecole » : les programmes scolaires, sur ce PC.

Entrée : `~/jarvis-data/ecole/<niveau>/programme.md` (la synthèse de l'année, écrite par ecole_extraire.py) et les PDF
officiels de `~/jarvis-data/ecole/<niveau>/officiel/` (réglage famille.ecole_dossier). Sortie :
`~/.local/share/jarvis/connaissances/ecole.sqlite3`. Un même PDF rangé sous plusieurs niveaux (liens physiques) n'entre
qu'une fois, avec les étiquettes de tous ses niveaux. Indexation ici même, un document après l'autre (vecteurs par
Ollama, bge-m3, sinon le secours) ; un document déjà prêt n'est pas refait (`--refaire` pour tout reprendre).

    cd core && .venv/bin/python scripts/connaissances_ecole.py [--refaire]

Aucun réseau hors d'Ollama local (et de Mistral seulement pour un scan, si la clé est au trousseau).
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core.memoire.connaissances import bases
from jarvis_core.memoire.connaissances.index import PRET, Index
from jarvis_core.modules.famille.ecole import programme

BASE = "ecole"


def fichiers(racine: Path) -> list[tuple[Path, str, str]]:
    """(fichier, titre, niveau) : la synthèse de chaque niveau, puis ses PDF officiels."""
    out: list[tuple[Path, str, str]] = []
    for d in sorted(p for p in racine.iterdir() if p.is_dir() and not p.name.startswith(("_", "."))):
        niveau = programme.niveau_de(d.name) or d.name.upper()
        if (d / "programme.md").is_file():
            out.append((d / "programme.md", f"Programme de l'année {niveau} (synthèse)", niveau))
        out += [(f, f.stem, niveau) for f in sorted((d / "officiel").glob("*.pdf"))]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refaire", action="store_true", help="réindexer aussi les documents déjà prêts")
    args = ap.parse_args()
    from jarvis_core.connexions.ollama import client

    client.DELAI_S = 3600.0  # un import peut attendre son tour derrière un autre programme qui se sert d'Ollama
    debut = time.monotonic()
    a_faire: list[str] = []
    for f, titre, niveau in fichiers(programme.dossier()):
        doc, nouveau = bases.ajouter(BASE, f, titre=titre, etiquettes=(niveau,), file_attente=False)
        if (nouveau or args.refaire or doc["etat"] != PRET) and doc["id"] not in a_faire:
            a_faire.append(doc["id"])
        print(f"{'+' if nouveau else '='} {niveau:4} {f.name}", flush=True)
    for i, doc_id in enumerate(a_faire, 1):
        t0 = time.monotonic()
        d = bases.indexer(BASE, doc_id)
        note = f" ({d['erreur']})" if d["erreur"] else ""
        print(
            f"[{i}/{len(a_faire)}] {d['titre']} : {d['etat']}, {d['pages']} p., {d['passages']} passages, "
            f"{d['modele'] or 'sans vecteurs'}, {time.monotonic() - t0:.1f} s{note}",
            flush=True,
        )
    c = Index(BASE).compter()
    print(
        f"base {BASE} : {c['documents']} documents {c['etats']}, {c['passages']} passages "
        f"({c['avec_vecteurs']} avec vecteurs), {c['taille'] / 2**20:.1f} Mo, en {time.monotonic() - debut:.0f} s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
