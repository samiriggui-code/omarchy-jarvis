"""Greffons, tâches 9 et 10 : l'atelier relit en lecture seule, écrit le rapport et sa carte, puis corrige sur une
branche fille. Un FAUX `claude` (script shell) rejoue une réponse préparée et note ses arguments : aucun vrai Claude
Code, aucun réseau. HOME est un dossier temporaire (rapports, graphe, notes).

    cd core && .venv/bin/python -m jarvis_core.tests relecture
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TMP = Path(tempfile.mkdtemp(prefix="smoke-relecture-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")
os.environ["JARVIS_PROJECTS_ROOT"] = str(TMP / "Projects")
os.environ["JARVIS_STUDIO_CODEUR"] = "claude"
for _cle in ("GIT_DIR", "GIT_WORK_TREE"):
    os.environ.pop(_cle, None)

from jarvis_core.modules.dev.sessions import relecture, studio_codeur  # noqa: E402
from jarvis_core.modules.dev.sessions import studio_tools as st  # noqa: E402
from jarvis_core.socle.moteur import agent_sdk  # noqa: E402
from jarvis_core.socle.util import ui_hook  # noqa: E402

ROOT = TMP / "bin"
ROOT.mkdir()
PROJETS = TMP / "Projects"
st.PROJECTS = PROJETS
st._remember = lambda *a, **k: None                       # aucune note Obsidian
studio_codeur.releve_disponible = lambda: False            # jamais la relève
agent_sdk.USAGE_LOG = TMP / "claude-usage.jsonl"
PROMPTS: list[str] = []
ui_hook.prompt = PROMPTS.append
ENV_GIT = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
REMARQUES = [
    {"gravite": "important", "fichier": "app.py", "ligne": 2, "probleme": "division par zéro", "correction": "tester b"},
    {"gravite": "nit", "fichier": "app.py", "ligne": 1, "probleme": "nom peu clair", "correction": "renommer"},
]


def git(d: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(d), *args], check=True, capture_output=True, text=True, env=ENV_GIT).stdout.strip()


def faux_claude(texte: str) -> None:
    """Le faux claude écrit ses arguments, puis un événement `result` portant `texte`."""
    (ROOT / "sortie").write_text(json.dumps({"type": "result", "result": texte}) + "\n", encoding="utf-8")
    f = ROOT / "claude"
    f.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > {ROOT}/args\ncat {ROOT}/sortie\n')
    f.chmod(0o755)
    (ROOT / "args").unlink(missing_ok=True)


st.claude_bin = lambda: str(ROOT / "claude")  # type: ignore[assignment]


def depot(nom: str, *, branche: str = "essai") -> Path:
    d = PROJETS / nom
    d.mkdir(parents=True)
    git(d, "init", "-q", "-b", "main")
    (d / "app.py").write_text("def f(a, b):\n    return a / b\n", encoding="utf-8")
    git(d, "add", "-A")
    git(d, "commit", "-qm", "un")
    if branche != "main":
        git(d, "switch", "-qc", branche)
        (d / "app.py").write_text("def f(a, b):\n    return a / b + 1\n", encoding="utf-8")
        git(d, "commit", "-qam", "deux")
    return d


def bloc(remarques: list[dict[str, Any]]) -> str:
    return f"Voici la relecture.\n{relecture.DEBUT}\n{json.dumps(remarques)}\n{relecture.FIN}\n"


async def studio(action: str, name: str, text: str = "") -> str:
    r = await st.studio.handler({"action": action, "name": name, "text": text})
    tache = st._jobs.get(name)
    if tache is not None:
        await asyncio.wait_for(tache, 20)
    return str(r["content"][0]["text"])


def test_a_relire_lecture_seule_et_rapport() -> None:
    depot("demo")
    faux_claude(bloc(REMARQUES))
    reponse = asyncio.run(studio("relire", "demo"))
    assert "relecture lancée" in reponse and "coupée" in reponse, reponse
    args = (ROOT / "args").read_text().split("\n")
    assert args[args.index("--allowedTools") + 1] == relecture.OUTILS
    assert args[args.index("--disallowedTools") + 1] == relecture.INTERDITS
    assert args[args.index("--permission-mode") + 1] == "default" and "acceptEdits" not in args
    d = relecture.dernier("demo")
    assert d is not None and d["branche"] == "essai", d
    assert [r.gravite for r in d["remarques"]] == ["important", "nit"]
    texte = d["rapport"].read_text()
    assert "#L2" in texte and "Relecture de demo · essai" in texte
    assert "studio avec action corriger" in PROMPTS[-1] and "1 problème" in PROMPTS[-1], PROMPTS[-1]
    assert "coupée" not in asyncio.run(studio("relire", "demo"))            # la note : une fois seulement


def test_b_rien_a_relire() -> None:
    depot("vide", branche="main")
    (ROOT / "args").unlink(missing_ok=True)
    reponse = asyncio.run(studio("relire", "vide"))
    assert "rien n'a changé" in reponse and not (ROOT / "args").exists(), reponse


def test_c_pas_un_depot() -> None:
    (PROJETS / "sansgit").mkdir()
    (ROOT / "args").unlink(missing_ok=True)
    reponse = asyncio.run(studio("relire", "sansgit"))
    assert "pas un dépôt git" in reponse and not (ROOT / "args").exists(), reponse


def test_d_rapport_illisible() -> None:
    depot("brouillon")
    faux_claude("Tout va bien, je crois.")
    asyncio.run(studio("relire", "brouillon"))
    d = relecture.dernier("brouillon")
    assert d is not None and d["remarques"] is None
    assert "Tout va bien, je crois." in d["rapport"].read_text()
    assert "Ne propose rien d'autre" in PROMPTS[-1] and "rapport illisible" in PROMPTS[-1]


def test_e_carte_ouvre_le_rapport() -> None:
    from jarvis_core.modules.memoire.graphe import graphe_tools, stockage
    from jarvis_core.socle.util import _proc

    d = relecture.dernier("demo")
    assert d is not None
    ident = relecture.ident_carte("demo", d["rapport"])
    assert stockage.carte(ident) is not None
    lances: list[tuple[str, ...]] = []
    vrai = _proc._spawn
    _proc._spawn = lambda *a, **k: lances.append(a)  # type: ignore[assignment]
    try:
        asyncio.run(graphe_tools._ouvrir(ident))
    finally:
        _proc._spawn = vrai
    assert lances == [("code", str(d["rapport"]))], lances


def _sans_musique() -> None:
    from jarvis_core.brain import mission_launch

    async def rien(*a: Any, **k: Any) -> bool:
        return False

    mission_launch.music_start = rien  # type: ignore[assignment]
    mission_launch.music_stop = rien  # type: ignore[assignment]


def test_f_corriger_sur_branche_fille() -> None:
    _sans_musique()
    d = PROJETS / "demo"
    tete = git(d, "rev-parse", "essai")
    faux_claude("Corrigé.")
    reponse = asyncio.run(studio("corriger", "demo"))
    assert "correction lancée" in reponse, reponse
    assert git(d, "rev-parse", "--abbrev-ref", "HEAD").startswith("jarvis/correction-")
    assert git(d, "rev-parse", "HEAD") == tete
    args = (ROOT / "args").read_text()
    assert "division par zéro" in args and "nom peu clair" not in args and "ne pousse pas" in args


def test_g_corriger_refuse_si_modifications() -> None:
    d = PROJETS / "demo"
    git(d, "switch", "-q", "essai")
    (d / "app.py").write_text("x = 1\n", encoding="utf-8")
    (ROOT / "args").unlink(missing_ok=True)
    reponse = asyncio.run(studio("corriger", "demo"))
    assert "non commitées" in reponse and not (ROOT / "args").exists(), reponse
    assert git(d, "rev-parse", "--abbrev-ref", "HEAD") == "essai"


def test_h_corriger_sans_relecture() -> None:
    depot("jamais")
    assert "pas de relecture récente" in asyncio.run(studio("corriger", "jamais"))


def main() -> None:
    print("smoke relecture")
    for nom, f in sorted(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
            print(f"  ✓ {nom[7:].replace('_', ' ')}")
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc!r}")
        sys.exit(1)
