"""L'installation sur la session (chantier « Jarvis structuré », étape 11) : `jarvis_core/installation.py`.

Toujours dans un dossier temporaire qui tient lieu de $HOME : rien n'est posé dans ~/.config, ~/.local/bin, systemd ni
Hyprland, et `systemctl` n'est jamais lancé.
- à blanc par défaut : le plan est affiché, rien n'est écrit ;
- `--poser` : chaque unité copiée à l'identique, chaque commande en lien, les raccourcis ajoutés une seule fois ;
- relancé, tout est « en place » (idempotent) ; un bindings.lua absent n'est jamais créé.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import installation as I

CORE = Path(__file__).resolve().parents[1]
DEPOT = CORE.parent


@pytest.fixture(autouse=True)
def sans_systemctl(monkeypatch: pytest.MonkeyPatch) -> None:
    def interdit() -> None:
        raise AssertionError("systemctl lancé pendant un test")

    monkeypatch.setattr(I, "_recharger_systemd", interdit)


def _bindings(cible: Path, texte: str) -> Path:
    f = cible / ".config/hypr/bindings.lua"
    f.parent.mkdir(parents=True)
    f.write_text(texte, encoding="utf-8")
    return f


def test_plan_sur_un_dossier_vide(tmp_path: Path) -> None:
    actions = I.plan(tmp_path)
    unites = [a for a in actions if a.genre == "unité"]
    assert {a.source.name for a in unites if a.source} == {
        p.name for p in (DEPOT / "omarchy/systemd").iterdir() if p.suffix in (".service", ".timer")
    }
    assert any(a.genre == "commande" and a.cible.name == "jarvis" for a in actions)
    assert all(a.statut == "à poser" for a in actions if a.genre != "raccourci")
    assert [a.statut for a in actions if a.genre == "raccourci"] == ["absent"]


def test_a_blanc_par_defaut(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _bindings(tmp_path, "-- rien\n")
    assert I.main(["--cible", str(tmp_path)]) == 0
    assert I.main(["--cible", str(tmp_path), "--poser", "--a-blanc"]) == 0
    assert "à blanc" in capsys.readouterr().out
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")) == [
        ".config",
        ".config/hypr",
        ".config/hypr/bindings.lua",
    ]


def test_poser_puis_relancer(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = _bindings(tmp_path, '-- exemple commenté : o.bind("F12", "x", "jarvis-ui toggle")\n')
    assert I.main(["--cible", str(tmp_path), "--poser"]) == 0
    assert "Rien n'est démarré" in capsys.readouterr().out
    for src in (DEPOT / "omarchy/systemd").glob("*.service"):
        dst = tmp_path / ".config/systemd/user" / src.name
        assert dst.read_bytes() == src.read_bytes() and dst.stat().st_mode & 0o777 == 0o644
    lien = tmp_path / ".local/bin/jarvis"
    assert lien.is_symlink() and lien.resolve() == (DEPOT / "omarchy/bin/jarvis").resolve()
    texte = f.read_text(encoding="utf-8")
    assert texte.count(I.RACCOURCIS) == 1 and f"-- <<< {I.REPERE} <<<" in texte
    assert all(a.statut == "en place" for a in I.plan(tmp_path))
    assert I.poser(I.plan(tmp_path)) == []
    assert f.read_text(encoding="utf-8") == texte


def test_unite_changee_remplacee_et_lien_etranger(tmp_path: Path) -> None:
    unite = tmp_path / ".config/systemd/user/jarvis-core.service"
    unite.parent.mkdir(parents=True)
    unite.write_text("[Unit]\nDescription=ancienne\n", encoding="utf-8")
    lien = tmp_path / ".local/bin/jarvis-ui"
    lien.parent.mkdir(parents=True)
    lien.symlink_to(tmp_path / "ailleurs")
    par = {(a.genre, a.cible.name): a.statut for a in I.plan(tmp_path)}
    assert par[("unité", "jarvis-core.service")] == "à remplacer"
    assert par[("commande", "jarvis-ui")] == "à remplacer"
    I.poser(I.plan(tmp_path))
    assert unite.read_bytes() == (DEPOT / "omarchy/systemd/jarvis-core.service").read_bytes()
    assert lien.resolve() == (DEPOT / "omarchy/bin/jarvis-ui").resolve()


def test_meme_bloc_que_jarvis_restore_omarchy() -> None:
    restore = (DEPOT / "omarchy/bin/jarvis-restore-omarchy").read_text(encoding="utf-8")
    assert I.RACCOURCIS in restore and I.PRESENT in restore
    assert all((DEPOT / "omarchy/systemd" / u).is_file() for u in I.A_ACTIVER)


def test_lanceur_omarchy() -> None:
    texte = (DEPOT / "omarchy/installer").read_text(encoding="utf-8")
    assert "-m jarvis_core.installation" in texte
