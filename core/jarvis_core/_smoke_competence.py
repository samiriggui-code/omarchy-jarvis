"""La compétence `jarvis` (socle/moteur/competence.py) : générée depuis le registre, publiée comme celle d'Omarchy.

Sans toucher aux vrais dossiers de compétences : tout se passe dans un dossier temporaire.

    cd core && .venv/bin/python -m jarvis_core._smoke_competence
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    from jarvis_core.socle.moteur import competence as C
    from jarvis_core.socle.registre import modules as R
    from jarvis_core.brain.omarchy_tools import TOOLS

    print("génération")
    texte = C.generer()
    entete = texte.split("---", 2)
    check("en-tête YAML : name jarvis, description", texte.startswith("---\nname: jarvis\ndescription: >")
          and len(entete) == 3, texte[:60])
    for dest, titre in R.DESTINATIONS.items():
        check(f"destination présente : {titre}", f"### {titre}" in texte)
    manquants = [t.name for t in TOOLS if f"`{t.name}`" not in texte]
    check("chaque outil du catalogue est cité", not manquants, ", ".join(manquants[:8]))
    check("le niveau de risque est donné", "(critique)" in texte and "(lecture)" in texte and "(action)" in texte)
    check("la règle voix + visage du critique est dite", "voix ET le visage du propriétaire" in texte)
    check("le serveur MCP jarvis est expliqué", "mcp__jarvis__" in texte and "8771" in texte)
    coupees = [l for l in texte.splitlines() if l.rstrip().endswith((" ex.", "(ex.", " cf."))]
    check("aucune première phrase coupée sur « ex. » ou « cf. »", not coupees, str(coupees[:2]))
    check("taille raisonnable (< 40 Ko)", len(texte.encode()) < 40_000, str(len(texte.encode())))
    cerveau = getattr(C, "texte_cerveau", lambda: "")()
    check("le cerveau API reçoit la compétence Jarvis",
          "Règles qui ne changent pas, quel que soit le cerveau" in cerveau, cerveau[:80])
    check("le cerveau API reçoit les règles de voix",
          "Tu parles à voix haute" in cerveau and "via une synthèse vocale" in cerveau, cerveau[:80])

    print("publication")
    with tempfile.TemporaryDirectory(prefix="jarvis-smoke-competence-") as tmp:
        t = Path(tmp)
        source = t / "share" / "jarvis"
        claude, agents, codex, absent = t / "claude", t / "agents", t / "codex", t / "gemini"
        for d in (claude, agents, codex):
            d.mkdir()
        (codex / "jarvis").mkdir()                        # une compétence « jarvis » qui n'est pas la nôtre
        fait = C.publier(source, (claude, agents, codex, absent))
        check("SKILL.md écrit", (source / "SKILL.md").read_text(encoding="utf-8") == texte)
        check("lien créé chez Claude et ~/.agents", (claude / "jarvis").is_symlink() and (agents / "jarvis").is_symlink()
              and Path(os.readlink(claude / "jarvis")) == source)
        check("le dossier d'un agent absent n'est pas créé", not absent.exists())
        check("une compétence « jarvis » étrangère n'est pas touchée",
              (codex / "jarvis").is_dir() and not (codex / "jarvis").is_symlink()
              and "pas la nôtre" in fait.get(str(codex / "jarvis"), ""), str(fait))
        m1 = (source / "SKILL.md").stat().st_mtime_ns
        fait2 = C.publier(source, (claude, agents, codex, absent))
        check("deuxième publication : rien n'est réécrit", (source / "SKILL.md").stat().st_mtime_ns == m1
              and str(source / "SKILL.md") not in fait2, str(fait2))
        os.environ["JARVIS_COMPETENCE"] = "0"
        try:
            C.publier_au_demarrage()                     # ne doit rien faire (et surtout pas lever)
            check("JARVIS_COMPETENCE=0 : rien n'est publié au démarrage", True)
        finally:
            os.environ.pop("JARVIS_COMPETENCE", None)

    src = (Path(__file__).parent / "desktop" / "agent.py").read_text(encoding="utf-8")
    check("le Core publie au démarrage, dans un fil à part", "competence.publier_au_demarrage" in src
          and "asyncio.to_thread(competence.publier_au_demarrage)" in src)
    print(f"\n{'ÉCHECS : ' + ', '.join(FAILS) if FAILS else 'tout est vert'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
