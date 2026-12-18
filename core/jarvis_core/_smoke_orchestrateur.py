"""Smoke — orchestrateur (méthode des trois agents) : lots, contrôles, rendu du front, décision, dossiers git.

Sans réseau, sans Claude Code, sans interface : les règles pures (`socle/moteur/orchestrateur_regles.py`, chargé seul) et un
dépôt git jetable (worktrees des sous-agents, livraison en local, intégration par l'orchestrateur).

    python -m jarvis_core._smoke_orchestrateur
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

_spec = importlib.util.spec_from_file_location("orchestrateur_regles", Path(__file__).parent / "socle" / "moteur" / "orchestrateur_regles.py")
R = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(R)

TACHES = {"backend": [{"id": "B1", "titre": "API clients", "consigne": "CRUD", "criteres": ["tests"]},
                      {"id": "B2", "titre": "API sites", "consigne": "CRUD", "depend": ["B1"]}],
          "front": [{"id": "F1", "titre": "Liste des clients", "consigne": "écran", "depend": ["B1"]},
                    {"id": "F2", "titre": "Accueil", "consigne": "écran"}]}


def test_a_lots() -> None:
    t = R.lire_taches("```json\n" + json.dumps(TACHES) + "\n```")
    assert [l["id"] for l in t["backend"]] == ["B1", "B2"] and t["front"][1]["depend"] == []
    assert R.prochain_lot(t, "backend", set())["id"] == "B1"
    assert R.prochain_lot(t, "front", set()) is None                 # F1 attend B1 : on ne saute pas devant
    assert R.prochain_lot(t, "front", {"B1"})["id"] == "F1"
    assert R.prochain_lot(t, "backend", {"B1"}, {"B2"}) is None      # B2 bloqué
    assert R.prochain_lot(t, "front", {"B1"}, {"F1"})["id"] == "F2"
    assert not R.termine(t, {"B1", "B2", "F1"}) and R.termine(t, {"B1", "B2", "F1", "F2"})
    for mauvais in ('{"backend": []}', '{"backend": [{"id": "B1"}, {"id": "B1"}]}',
                    '{"front": [{"id": "F1", "depend": ["B9"]}]}'):
        try:
            R.lire_taches(mauvais)
        except ValueError:
            continue
        raise AssertionError(mauvais)
    print("  ✓ lots : lecture, dépendances, ordre, blocage, fin")


def test_b_controles() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "frontend").mkdir()
        (d / "frontend/package.json").write_text(json.dumps({"scripts": {"dev": "next dev", "typecheck": "tsc",
                                                                          "build": "next build", "test": "vitest"}}))
        [(dossier, cmd)] = R.controles(d, "front")
        assert dossier == d / "frontend" and "npm run typecheck" in cmd and "npm run build" in cmd and "CI=1 npm test" in cmd
        (d / "frontend/pnpm-lock.yaml").write_text("")
        assert "pnpm run build" in R.controles(d, "front")[0][1]
        (d / "core/tests").mkdir(parents=True)
        (d / "core/requirements.txt").write_text("fastapi\n")
        [(dossier, cmd)] = R.controles(d, "backend")
        assert dossier == d / "core" and cmd.endswith("python -m pytest -q") and "requirements.txt" in cmd
        assert R.controles(Path(tmp) / "vide", "backend") == []
    print("  ✓ contrôles relancés par l'orchestrateur (front : typecheck, build, tests ; backend : pytest)")


def test_c_rendu() -> None:
    assert R.erreur_front(200, "<html><body>Bonjour</body></html>") is None
    assert R.erreur_front(None, "") == "le serveur de dev ne répond pas"
    assert "500" in R.erreur_front(500, "")
    assert R.erreur_front(200, "<div>Unhandled Runtime Error</div>") == "erreur d'exécution React/Next.js"
    assert R.erreur_front(200, "Failed to compile ./app/page.tsx") == "erreur de compilation"
    assert R.erreur_front(200, '<nextjs-portal data-nextjs-dialog="">') == "fenêtre d'erreur Next.js"
    print("  ✓ rendu du front : erreurs Next.js, React et serveur repérées")


def test_d_decision() -> None:
    assert R.decision(commits=2, controles_ok=True, essais=0) == "integrer"
    assert R.decision(commits=2, controles_ok=False, essais=0) == "corriger"
    assert R.decision(commits=0, controles_ok=True, essais=1) == "corriger"
    assert R.decision(commits=1, controles_ok=False, essais=R.MAX_ESSAIS) == "bloque"
    assert R.branche_agent("main", "front") == "jarvis/equipe-front"
    assert R.branche_agent("jarvis/factures", "backend") == "jarvis/factures-backend"
    ex = R.exclure_agents("# déjà là\n*.log\n")
    assert ex.endswith("/.agents/\n") and R.exclure_agents(ex) == ex
    print("  ✓ décision (intégrer, corriger, bloqué), branches des agents, .agents/ exclu une seule fois")


def _git(cwd: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout.strip()


def test_e_depot() -> None:
    """Le circuit git réel : worktrees dans .agents/, commit local de l'agent, rien de sale dans le projet, merge."""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "projet"
        p.mkdir()
        _git(p, "init", "-q", "-b", "main")
        _git(p, "config", "user.email", "jarvis@exemple.fr")
        _git(p, "config", "user.name", "Jarvis")
        (p / "README.md").write_text("projet\n")
        _git(p, "add", ".")
        _git(p, "commit", "-q", "-m", "init")
        (p / ".git/info").mkdir(exist_ok=True)
        (p / ".git/info/exclude").write_text(R.exclure_agents(""))
        for role in R.ROLES:
            _git(p, "worktree", "add", "-q", "-b", R.branche_agent("main", role), str(R.worktree(p, role)), "main")
        R.coordination(p).mkdir()
        assert _git(p, "status", "--porcelain") == "", "l'atelier .agents/ salit le projet"
        wt = R.worktree(p, "backend")
        (wt / "api.py").write_text("print('api')\n")
        _git(wt, "add", ".")
        _git(wt, "commit", "-q", "-m", "B1")
        br = R.branche_agent("main", "backend")
        assert _git(p, "rev-list", "--count", f"main..{br}") == "1"      # visible sans aucun push
        _git(p, "merge", "-q", "--no-ff", "-m", "Orchestrateur : intègre B1", br)
        assert (p / "api.py").is_file() and _git(p, "rev-list", "--count", f"main..{br}") == "0"
        _git(R.worktree(p, "front"), "merge", "-q", "--no-edit", "main")  # l'autre agent repart de l'intégration
        assert (R.worktree(p, "front") / "api.py").is_file()
    print("  ✓ dépôt : worktrees dans .agents/, livraison locale, intégration par merge, sans push")


def main() -> int:
    print("Smoke orchestrateur")
    for t in (test_a_lots, test_b_controles, test_c_rendu, test_d_decision, test_e_depot):
        t()
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
