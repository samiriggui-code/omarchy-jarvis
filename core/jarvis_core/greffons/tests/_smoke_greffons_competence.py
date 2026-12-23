"""Greffons, tâche 4 : installer une compétence épinglée (texte seulement, `allowed-tools` retiré), l'allumer avec
l'accord de samir, ne jamais toucher un `~/.claude/skills/<nom>` étranger, désinstaller sans rien laisser.

Un faux dépôt git local (`file://`), HOME et JARVIS_CONFIG temporaires : aucun réseau.

    cd core && .venv/bin/python -m jarvis_core.tests greffons_competence
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-greffons-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")
for _cle in ("GIT_DIR", "GIT_WORK_TREE"):
    os.environ.pop(_cle, None)

from jarvis_core.greffons import competence  # noqa: E402
from jarvis_core.greffons.catalogue import COMPETENCE, Greffon  # noqa: E402
from jarvis_core.socle.config import config  # noqa: E402
from jarvis_core.socle.securite import owner_gate  # noqa: E402

SKILL = "---\nname: essai\nallowed-tools:\n  - Read\n  - Bash\ndescription: d\n---\n# Essai, version {v}\n"


def git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env=env).stdout.strip()


def faux_depot(nom: str) -> Greffon:
    d = TMP / f"depot-{nom}"
    (d / "reference").mkdir(parents=True)
    (d / "scripts").mkdir()
    git(d, "init", "-q")
    (d / "SKILL.md").write_text(SKILL.format(v=1), encoding="utf-8")
    (d / "reference/a.md").write_text("guide\n", encoding="utf-8")
    (d / "scripts/x.py").write_text("print(1)\n", encoding="utf-8")
    (d / "scripts/x.py").chmod(0o755)
    git(d, "add", "-A")
    git(d, "commit", "-qm", "un")
    premier = git(d, "rev-parse", "HEAD")
    (d / "SKILL.md").write_text(SKILL.format(v=2), encoding="utf-8")
    git(d, "commit", "-qam", "deux")
    return Greffon(nom=nom, sorte=COMPETENCE, titre=f"Compétence {nom}", description="d", depot=f"file://{d}",
                   commit=premier, licence="MIT", garder=("SKILL.md", "reference/", "assets/"))


ESSAI = faux_depot("essai")


def accord() -> None:
    owner_gate.heard("oui")


def test_a_retirer_allowed_tools_liste_et_ligne() -> None:
    for entete in ("allowed-tools:\n  - Read\n  - Bash\n", "allowed-tools: Read, Bash\n"):
        t = f"---\nname: x\n{entete}description: d\n---\nallowed-tools: dans le corps\n"
        sortie, retire = competence.retirer_allowed_tools(t)
        assert sortie == "---\nname: x\ndescription: d\n---\nallowed-tools: dans le corps\n", sortie
        assert retire.startswith("allowed-tools:")
    sans = "# pas d'en-tête\nallowed-tools: x\n"
    assert competence.retirer_allowed_tools(sans) == (sans, "")


def test_b_installer_epingle_texte_seulement() -> None:
    ok, phrase = competence.installer(ESSAI)
    d = competence.DOSSIER / "essai"
    assert ok, phrase
    assert (d / "reference/a.md").exists() and not (d / "scripts").exists()
    texte = (d / "SKILL.md").read_text(encoding="utf-8")
    assert "allowed-tools" not in texte and "version 1" in texte
    assert config.greffons_ecrits() == {"essai": False}
    assert not (competence.SKILLS / "essai").exists()
    vue = competence.apercu("essai")
    assert vue is not None and vue["modifie"] and "Bash" in vue["retire"] and "SKILL.md" in vue["fichiers"]


def test_c_allumer_demande_accord_puis_lie() -> None:
    ok, phrase = competence.allumer("essai")
    assert not ok and phrase.startswith("ACCORD:") and "oui" in phrase
    accord()
    ok, phrase = competence.allumer("essai")
    assert ok, phrase
    assert (competence.SKILLS / "essai").resolve() == (competence.DOSSIER / "essai").resolve()
    assert config.greffons_ecrits()["essai"] is True and competence.sante("essai")["ok"]
    assert not competence.installer(ESSAI)[0]                 # allumée : pas de réinstallation par-dessous


def test_d_dossier_etranger_jamais_touche() -> None:
    autre = faux_depot("autre")
    assert competence.installer(autre)[0]
    etranger = competence.SKILLS / "autre"
    etranger.mkdir(parents=True)
    (etranger / "a-moi.md").write_text("x", encoding="utf-8")
    ok, phrase = competence.allumer("autre")
    assert not ok and "n'y touche pas" in phrase and not phrase.startswith("ACCORD:")
    competence.couper("autre")
    competence.desinstaller("autre")
    assert (etranger / "a-moi.md").exists()


def test_e_fichier_modifie_apres_installation_refuse() -> None:
    competence.couper("essai")
    skill = competence.DOSSIER / "essai/SKILL.md"
    skill.write_text(skill.read_text(encoding="utf-8") + "ajout\n", encoding="utf-8")
    ok, phrase = competence.allumer("essai")
    assert not ok and "changé" in phrase
    assert not competence.sante("essai")["ok"]


def test_f_executable_refuse() -> None:
    piege = Greffon(nom="piege", sorte=COMPETENCE, titre="Piège", description="d", depot=ESSAI.depot,
                    commit=ESSAI.commit, garder=("SKILL.md", "scripts/"))
    ok, phrase = competence.installer(piege)
    assert not ok and "exécutable" in phrase and "piege" not in config.greffons_ecrits()


def test_g_desinstaller_ne_laisse_rien() -> None:
    competence.desinstaller("essai")
    assert not (competence.DOSSIER / "essai").exists() and not (competence.SKILLS / "essai").is_symlink()
    assert "essai" not in config.greffons_ecrits()


def main() -> None:
    print("greffons — compétence")
    owner_gate.reset()
    for nom, f in sorted(globals().items()):
        if nom.startswith("test_") and callable(f):
            f()
            print(f"  ✓ {nom[7:].replace('_', ' ')}")
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc}")
        sys.exit(1)
