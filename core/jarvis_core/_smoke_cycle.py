"""Arrêt / démarrage (11/10) : sauvegarde sans toucher aux dossiers, liste cochée, annonces, règle des serveurs de dev.
Tout se passe dans des dossiers temporaires : ni vrai projet, ni vraie base, ni vrai serveur.

    cd core && .venv/bin/python -m jarvis_core._smoke_cycle
"""
from __future__ import annotations

import asyncio
import subprocess
import tempfile
import types
from pathlib import Path

from jarvis_core.brain import devservers as D
from jarvis_core.desktop import cycle as C

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


class Bridge:
    def __init__(self) -> None:
        self.out: list[dict] = []

    def emit(self, m: dict) -> None:
        self.out.append(m)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())

    # 1) instantané : le travail non commité est sauvé dans une ref, le dossier n'est pas touché
    repo = tmp / "projet"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "a.txt").write_text("v1")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], check=True)
    (repo / "a.txt").write_text("travail en cours")
    ref = C.instantane(repo, "projet-backend", "20261011-230000")
    check("travail non commité → instantané dans refs/jarvis/sauvegardes", bool(ref) and ref.startswith("refs/jarvis/sauvegardes/"))
    check("le dossier n'est pas touché (le travail est toujours là, non commité)", (repo / "a.txt").read_text() == "travail en cours"
          and subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout.strip() != "")
    contenu = subprocess.run(["git", "-C", str(repo), "show", f"{ref}:a.txt"], capture_output=True, text=True).stdout
    check("l'instantané contient bien le travail", contenu == "travail en cours", contenu)
    subprocess.run(["git", "-C", str(repo), "checkout", "-q", "--", "."], check=True)
    check("rien de non commité → pas d'instantané", C.instantane(repo, "x", "20261011-230001") is None)

    # 3) avant l'arrêt : liste cochée, annonces, signal PRET
    C.STATE, C.PRET, C.MARQUE = tmp, tmp / "arret-pret", tmp / "redemarrage.json"
    dits: list[str] = []

    async def say(t: str) -> None:
        dits.append(t)

    agent = types.SimpleNamespace(bridge=Bridge(), _say_now=say)
    real_proj = C.sauver_projets
    C.sauver_projets = lambda stamp: (2, 1)
    try:
        asyncio.run(C.avant_arret(agent, "redemarrage"))
    finally:
        C.sauver_projets = real_proj
    lst = [m for m in agent.bridge.out if m.get("t") == "systeme"]
    check("annonce « je sauvegarde » puis « sauvegarde terminée, redémarrage en cours »",
          dits[:1] == ["Je sauvegarde le travail en cours."] and dits[-1] == "Sauvegarde terminée. Redémarrage en cours.", str(dits))
    check("la liste est cochée jusqu'au bout", lst and lst[-1]["fin"] and all(e["etat"] == "ok" for e in lst[-1]["etapes"]))
    check("le script d'arrêt reçoit le signal PRET", C.PRET.is_file())
    check("le prochain démarrage saura que c'était un redémarrage annoncé", '"annonce": true' in C.MARQUE.read_text())

    # extinction : rien n'est copié (la session est fermée en 5 s), l'âge de la dernière copie vérifiée est montré
    from jarvis_core.memoire import sauvegarde

    sauvegarde.SAUVEGARDES = tmp / "sauvegardes"
    agent.bridge.out.clear()
    C.sauver_projets = lambda stamp: (0, 0)
    try:
        asyncio.run(C.avant_arret(agent, "extinction"))
    finally:
        C.sauver_projets = real_proj
    etape = [m for m in agent.bridge.out if m.get("t") == "systeme"][-1]["etapes"][1]
    check("extinction sans copie récente : l'étape est en échec et le dit",
          etape["etat"] == "echec" and etape["detail"] == sauvegarde.dernier_etat()[1], str(etape))
    check("extinction : aucune copie commencée", not sauvegarde.SAUVEGARDES.exists())

    # 4) règle des serveurs de dev
    check("projet ouvert = une fenêtre porte son nom", D.ouvert("IchiVol", ["app.tsx - IchiVol - Visual Studio Code"]))
    check("projet fermé = aucune fenêtre ni agent", not D.ouvert("vieux", ["Firefox"]))
    srv = [types.SimpleNamespace(project="vieux", pid=1, kind="front"), types.SimpleNamespace(project="autark", pid=2, kind="front"),
           types.SimpleNamespace(project="ouvert", pid=3, kind="front")]
    real = (D.scan, D.lance_par_jarvis, D.stop)
    arretes: list[str] = []

    async def fake_stop(p, k=None):
        arretes.append(p)
        return [1]

    async def fake_clients(*_a):
        return [{"title": "x - ouvert - Visual Studio Code"}]

    from jarvis_core.socle.util import workspaces as W

    real_h = W._hypr_json
    D.scan, D.lance_par_jarvis, D.stop, W._hypr_json = (lambda: srv), (lambda pid: pid != 2), fake_stop, fake_clients
    try:
        candidats = asyncio.run(D.a_ceder("nouveau"))
        asyncio.run(D.ceder_place("nouveau"))
        sans_accord = list(arretes)
        asyncio.run(D.ceder_place("nouveau", accordes={"vieux", "ouvert", "autark"}))
    finally:
        D.scan, D.lance_par_jarvis, D.stop = real
        W._hypr_json = real_h
    check("a_ceder : seul le projet fermé lancé par Jarvis", candidats == ["vieux"], str(candidats))
    check("sans l'accord du propriétaire, rien ne s'arrête", sans_accord == [], str(sans_accord))
    check("avec son accord, le projet fermé cède sa place au nouveau", arretes == ["vieux"], str(arretes))
    check("un service permanent (AUTARK) et un projet ouvert ne sont jamais arrêtés, même accordés",
          "autark" not in arretes and "ouvert" not in arretes)

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
