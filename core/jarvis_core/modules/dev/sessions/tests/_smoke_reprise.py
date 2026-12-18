"""Reprise automatique après un redémarrage du Core (11/10), dans un dossier temporaire, sans agent réel.

    cd core && .venv/bin/python -m jarvis_core.modules.dev.sessions.tests._smoke_reprise
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import tempfile
from pathlib import Path

from jarvis_core.modules.dev.sessions import orchestrateur_tools as O
from jarvis_core.modules.dev.sessions import studio_tools as S

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def projet(root: Path, name: str, etat: dict) -> Path:
    d = root / name
    coord = d / ".agents" / "coordination"
    coord.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(d)], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m",
                    "Orchestrateur : intègre B1 (backend) — Squelette"], check=True)
    (coord / "TACHES.json").write_text(json.dumps({
        "backend": [{"id": "B1", "titre": "Squelette", "consigne": "c", "criteres": ["x"], "depend": []},
                    {"id": "B2", "titre": "Découverte", "consigne": "c", "criteres": ["x"], "depend": []}],
        "front": [{"id": "F1", "titre": "Page", "consigne": "c", "criteres": ["x"], "depend": []}]}), encoding="utf-8")
    (coord / "etat.json").write_text(json.dumps(etat), encoding="utf-8")
    return d


def main() -> int:
    root = Path(tempfile.mkdtemp())
    real_projects, real_dem = S.PROJECTS, O._demarrer
    S.PROJECTS = root
    O._equipes.clear()
    partis: list[tuple] = []

    def fake_dem(eq, role, correction=None, lot=None, reprise=False):
        from jarvis_core.socle.moteur import orchestrateur_regles as R

        lot = lot or R.prochain_lot(eq.taches, role, eq.faits, eq.bloques)
        if lot is None:
            return False
        eq.en_cours[role] = lot
        partis.append((eq.name, role, lot["id"], reprise))
        return True

    O._demarrer = fake_dem
    try:
        projet(root, "actif", {"cible": "main", "faits": [], "bloques": [], "essais": {}, "actif": True,
                               "en_cours": {"backend": "B2", "front": "F1"}})
        projet(root, "arrete", {"cible": "main", "faits": [], "bloques": [], "essais": {}, "actif": False})
        repris = asyncio.run(O.reprendre_apres_redemarrage())
        check("un projet lancé repart tout seul ; un projet arrêté ne repart pas", repris == ["actif"], str(repris))
        check("chaque agent reprend SON lot, en mode reprise", ("actif", "backend", "B2", True) in partis
              and ("actif", "front", "F1", True) in partis, str(partis))
        eq = O._equipes["actif"]
        check("B1, déjà intégré d'après git, compté comme fait (jamais refait)", "B1" in eq.faits, str(eq.faits))
        check("la consigne de reprise dit de garder le travail déjà fait",
              "ne repars PAS de zéro" in O._consigne(eq, "backend", eq.taches["backend"][1], None, reprise=True))
    finally:
        S.PROJECTS, O._demarrer = real_projects, real_dem
        O._equipes.clear()

    # Tâches de Claude Code (studio)
    S._EN_COURS = root / "studio-en-cours.json"
    appels: list[dict] = []

    async def fake_handler(a):
        appels.append(a)
        return {"content": [{"type": "text", "text": "ok"}]}

    real_handler = S.studio.handler
    S.studio.handler = fake_handler
    try:
        S._noter_en_cours("GlobalITSS", "Refonte de l'accueil")
        info = S.interrompues()["GlobalITSS"]
        ok = asyncio.run(S.reprendre("GlobalITSS", info))
        check("tâche coupée → relancée, sur le travail déjà fait", ok and appels and appels[-1]["action"] == "task"
              and appels[-1]["text"].startswith("[REPRISE") and "Refonte de l'accueil" in appels[-1]["text"], str(appels[-1:]))
        info = S._en_cours()["GlobalITSS"]
        check("la consigne d'origine est gardée (pas de préfixe empilé)", info["consigne"] == "Refonte de l'accueil", info["consigne"])
        asyncio.run(S.reprendre("GlobalITSS", S._en_cours()["GlobalITSS"]))
        ok3 = asyncio.run(S.reprendre("GlobalITSS", S._en_cours()["GlobalITSS"]))
        check("au-delà de 2 reprises : on ne relance plus (pas de boucle)", ok3 is False and "GlobalITSS" not in S._en_cours())
    finally:
        S.studio.handler = real_handler

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
