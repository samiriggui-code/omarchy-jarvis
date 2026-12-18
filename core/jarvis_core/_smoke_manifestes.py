"""Les manifestes des modules (3/11) : un dossier et un `module.toml` par module, seule source du registre.

Passe par le vrai chargeur (`brain/modules.charger`) : d'abord sur les vrais manifestes du dépôt, puis sur une copie
abîmée dans un dossier temporaire (fichier illisible, module mal rangé, clé mal écrite, destination inconnue) pour
prouver qu'un manifeste cassé ne fait pas tomber le Core : le module manque, `verifier()` le dit, les autres restent.

    cd core && .venv/bin/python -m jarvis_core._smoke_manifestes
"""
from __future__ import annotations

import logging
import shutil
import tempfile
import tomllib
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.registre import modules as M

    racine = M.MANIFESTES
    print("1. Les vrais manifestes")
    check("aucune erreur de chargement", not M.ERREURS_MANIFESTES, "; ".join(M.ERREURS_MANIFESTES[:3]))
    check("verifier() ne trouve rien", not M.verifier(), "; ".join(M.verifier()[:3]))
    dossiers = sorted(p for p in racine.glob("*/*") if p.is_dir() and p.name != "__pycache__")
    check("chaque dossier de module a son module.toml", all((d / "module.toml").is_file() for d in dossiers),
          str([str(d.relative_to(racine)) for d in dossiers if not (d / "module.toml").is_file()]))
    check("un module chargé par dossier", len(dossiers) == len(M.modules()), f"{len(dossiers)} ≠ {len(M.modules())}")
    dests_disque = {p.name for p in racine.iterdir() if p.is_dir() and p.name != "__pycache__"}
    check("chaque dossier de destination est déclaré", dests_disque == set(M.DESTINATIONS),
          str(dests_disque ^ set(M.DESTINATIONS)))
    check("modules rangés par destination, dans l'ordre de destinations.toml",
          [m.destination for m in M.modules()] == sorted((m.destination for m in M.modules()),
                                                          key=list(M.DESTINATIONS).index))
    ordres = {}
    for m in M.modules():
        t = tomllib.loads((racine / m.destination / m.module / "module.toml").read_text(encoding="utf-8"))
        ordres.setdefault(m.destination, []).append(t["module"].get("ordre"))
    check("chaque module a un ordre, sans doublon dans sa destination",
          all(None not in o and len(set(o)) == len(o) for o in ordres.values()), str(ordres))
    check("les essentiels viennent des manifestes et ne sont pas vides",
          bool(M.ESSENTIELS) and all(M.ESSENTIELS.values()) and set(M.ESSENTIELS) <= {m.module for m in M.modules()})

    print("2. Une copie abîmée ne fait pas tomber le registre")
    with tempfile.TemporaryDirectory() as tmp:
        copie = Path(tmp) / "modules"
        shutil.copytree(racine, copie, ignore=shutil.ignore_patterns("__pycache__"))
        a, b, c, d = (M.modules()[i] for i in (0, 1, 2, 3))
        (copie / a.destination / a.module / "module.toml").write_text("[module\nid = ", encoding="utf-8")
        mal = copie / b.destination / "ailleurs"
        (copie / b.destination / b.module).rename(mal)
        p = copie / c.destination / c.module / "module.toml"
        p.write_text(p.read_text(encoding="utf-8").replace("risque =", 'risqe = "lecture"\nrisque =', 1),
                     encoding="utf-8")
        p = copie / d.destination / d.module / "module.toml"
        p.write_text(p.read_text(encoding="utf-8").replace(f'destination = "{d.destination}"', 'destination = "nulle_part"'),
                     encoding="utf-8")
        dests, mods, ess, errs = M.charger(copie)
        ids = {m.module for m in mods}
        texte = " | ".join(errs)
        check("le manifeste illisible est signalé et son module manque",
              a.module not in ids and f"{a.destination}/{a.module}/module.toml illisible" in texte, texte)
        check("le module mal rangé est signalé et écarté", b.module not in ids and "ailleurs" in texte, texte)
        check("la clé mal écrite est signalée (le module reste)", c.module in ids and "risqe" in texte, texte)
        check("la destination inconnue est signalée", d.module not in ids and "nulle_part" in texte, texte)
        check("les autres modules restent chargés", len(mods) == len(M.modules()) - 3, f"{len(mods)}")
        check("les destinations restent lues", dests == M.DESTINATIONS)
        (copie / "destinations.toml").unlink()
        check("sans destinations.toml : registre vide et erreur, sans exception",
              M.charger(copie)[1] == () and "destinations.toml" in " ".join(M.charger(copie)[3]))

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
