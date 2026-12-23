"""Registre des modules du MCP (§5.2, §5.3, §5.5) : chaque outil rangé une fois, risques valides, doc à jour.

Sans appel à un outil : on lit le registre (`socle/registre/modules.py`), la liste des outils (`omarchy_tools.TOOLS`), le socle,
l'inventaire `docs/mark1/modules-mcp-mark1.md` et le tableau généré `docs/mark1/registre-modules.md`.

    cd core && .venv/bin/python -m jarvis_core._smoke_modules
"""
from __future__ import annotations

import inspect
import logging
import re
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def _inventaire(path: Path) -> tuple[dict[str, tuple[int, int]], dict[str, tuple[set[str], set[str]]]]:
    """Le document : {destination: (modules, outils)} de la vue d'ensemble, et {module: (outils, fichiers)} du détail."""
    texte = path.read_text(encoding="utf-8")
    vue, detail = {}, {}
    partie = texte.split("## Vue d'ensemble", 1)[1].split("## Détail", 1)[0]
    for l in partie.replace("*", "").splitlines():
        m = re.match(r"\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|\s*(\d+)", l)
        if m:
            vue[m.group(1).split(" (")[0].strip()] = (int(m.group(2)), int(m.group(3)))
    for l in texte.split("## Détail", 1)[1].splitlines():
        m = re.match(r"\|\s*\*\*(.+?)\*\*[^|]*\|(.*?)\|(.*?)\|\s*$", l)
        if m:
            outils = set(re.findall(r"`([a-z_0-9]+)`", m.group(2)))
            fichiers = set(re.findall(r"`([a-z_0-9]+)`", m.group(3).split("(+")[0]))
            detail[m.group(1)] = (outils, fichiers)
    return vue, detail


def main() -> int:
    logging.disable(logging.CRITICAL)
    from jarvis_core.socle.registre import modules as M
    from jarvis_core.brain import omarchy_tools as O

    noms = [t.name for t in O.tous()]  # modules coupés compris (un module peut l'être par défaut : automatisations)
    tous = [o for m in M.modules() for o in m.outils]

    print("1. Le registre et le code")
    errs = M.verifier()
    check("verifier() ne trouve rien", not errs, "; ".join(errs[:5]))
    rangs = [o.nom for o in tous]
    check("chaque outil de TOOLS est dans exactement un module", all(rangs.count(n) == 1 for n in noms),
          str([n for n in noms if rangs.count(n) != 1]))
    check("aucun outil inconnu", set(rangs) <= set(noms), str(set(rangs) - set(noms)))
    check("autant d'outils rangés que dans le code", len(rangs) == len(noms), f"{len(rangs)} / {len(noms)}")
    check("9 destinations", len({m.destination for m in M.modules()}) == 9 == len(M.DESTINATIONS))
    check("30 modules", len(M.modules()) == 30, str(len(M.modules())))
    check("chaque outil a un risque valide", all(o.risque in M.RISQUES for o in tous))
    check("le socle n'a aucun outil critique", all(M.risque(n) in (M.LECTURE, M.ACTION) for n in O.SOCLE),
          str([n for n in O.SOCLE if M.risque(n) == M.CRITIQUE]))
    check("le socle est lu dans omarchy_tools", {o.nom for o in tous if M.socle(o.nom)} == set(O.SOCLE))
    check("chaque critique dit pourquoi (note)", all(o.note for o in M.critiques()))
    check("garde-fous connus", all(g.id in M.GARDES for o in tous for g in o.garde_fous))

    print("2. Les fonctions")
    check("module_de('deploy') = production", getattr(M.module_de("deploy"), "module", None) == "production")
    check("module_de('inconnu') = None", M.module_de("inconnu") is None)
    check("risque('vps_health') = lecture", M.risque("vps_health") == M.LECTURE)
    check("risque('deploy') = critique", M.risque("deploy") == M.CRITIQUE)
    check("outils_de('satellites') = satellite, pieces, pi, android, tablette, satellites",
          M.outils_de("satellites") == ["satellite", "pieces", "pi", "android", "tablette", "satellites"])
    check("outils_de couvre tout", sorted(n for d in M.DESTINATIONS for n in M.outils_de(d)) == sorted(noms))
    check("omarchy_run (éteindre, redémarrer) : voix et visage", M.voix_et_visage("omarchy_run") == (True, True))
    check("un outil gardé par critique a voix et visage", M.voix_et_visage("deploy") == (True, True))

    print("3. Cohérence avec docs/mark1/modules-mcp-mark1.md")
    vue, detail = _inventaire(M._REPO / "docs/mark1/modules-mcp-mark1.md")
    for d, nom in M.DESTINATIONS.items():
        mods = [m for m in M.modules() if m.destination == d]
        attendu = (len(mods), sum(len(m.outils) for m in mods))
        check(f"vue d'ensemble : {nom} {attendu[0]} modules, {attendu[1]} outils", vue.get(nom) == attendu,
              f"document : {vue.get(nom)}")
    check("vue d'ensemble : total 30 / outils du code", vue.get("Total") == (len(M.modules()), len(noms)), str(vue.get("Total")))
    for m in M.modules():
        doc = detail.get(m.nom)
        if doc is None:
            check(f"module {m.nom} présent dans le détail", False, "absent")
            continue
        check(f"{m.nom} : mêmes outils", doc[0] == {o.nom for o in m.outils} | set(m.externes),
              f"document {sorted(doc[0])}, code {sorted(o.nom for o in m.outils)}")
        fichiers = {Path(inspect.getsourcefile(next(t for t in O.tous() if t.name == o.nom).handler)).stem for o in m.outils}
        check(f"{m.nom} : fichiers cités", fichiers <= doc[1], f"manquent {sorted(fichiers - doc[1])}")
    check("le détail n'a pas de module en trop", set(detail) == {m.nom for m in M.modules()},
          str(set(detail) - {m.nom for m in M.modules()}))

    print("4. Le tableau généré est à jour")
    md = M.REGISTRE_MD
    check("docs/mark1/registre-modules.md existe", md.is_file())
    check("il correspond au registre (sinon : python -m jarvis_core.socle.registre.modules --markdown)",
          md.is_file() and md.read_text(encoding="utf-8") == M.markdown())

    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'Tout est bon.'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
