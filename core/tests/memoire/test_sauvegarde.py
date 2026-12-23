"""La sauvegarde de la mémoire (`memoire/sauvegarde.py`) : une vraie copie, relue, puis restaurée dans un dossier jetable."""

from __future__ import annotations

import sqlite3
import tarfile
from pathlib import Path

import pytest

from jarvis_core.memoire import sauvegarde as S


@pytest.fixture
def maison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un dossier personnel fictif, rangé comme le vrai."""
    h, core = tmp_path / "maison", tmp_path / "core"
    monkeypatch.setattr(S, "MAISON", h)
    monkeypatch.setattr(S, "CORE", core)
    monkeypatch.setattr(S, "SAUVEGARDES", h / ".local/share/jarvis/sauvegardes")
    monkeypatch.setattr(S, "_autark", lambda dest: None)
    donnees = h / ".local/share/jarvis"
    for chemin, texte in {
        donnees / "journal/decisions/d.md": "on garde SQLite",
        donnees / "journal/projets-docs/copie.md": "copie d'un dépôt",
        donnees / "fil/2026-12-19.jsonl": "{}",
        h / ".config/jarvis/people.json": '{"alix": {}}',
        h / ".config/jarvis/cle.txt": "secret",
    }.items():
        chemin.parent.mkdir(parents=True, exist_ok=True)
        chemin.write_text(texte, encoding="utf-8")
    _base(donnees / "memoire/index.sqlite3")
    _base(core / "data/jarvis.db")
    (core / "data/users/local").mkdir(parents=True)
    for nom in ("memories.json", "face_profile"):
        (core / "data/users/local" / nom).write_text("{}", encoding="utf-8")
    return h


def _base(p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p)
    with c:
        c.execute("CREATE TABLE t(x)")
        c.execute("INSERT INTO t VALUES (42)")
    c.close()


def test_copie_puis_restauration(maison: Path, tmp_path: Path) -> None:
    ouverte = sqlite3.connect(
        maison / ".local/share/jarvis/memoire/index.sqlite3"
    )  # le Core s'en sert pendant la copie
    ouverte.execute("PRAGMA journal_mode=WAL")
    ouverte.execute("INSERT INTO t VALUES (43)")
    ouverte.commit()  # encore dans le fichier -wal
    d = S.sauver("20261219-120000")
    ouverte.close()
    assert d.stat().st_mode & 0o777 == 0o700 and (d / S.ARCHIVE).stat().st_mode & 0o777 == 0o600
    cible = tmp_path / "rendu"
    S.restaurer(d, cible)
    rendu = cible / "maison/.local/share/jarvis"
    with sqlite3.connect(rendu / "memoire/index.sqlite3") as c:
        assert [x for (x,) in c.execute("SELECT x FROM t")] == [42, 43]
    assert (rendu / "journal/decisions/d.md").read_text(encoding="utf-8") == "on garde SQLite"
    assert (cible / "maison/.config/jarvis/people.json").is_file() and (cible / "core/data/jarvis.db").is_file()
    assert not (rendu / "journal/projets-docs").exists()  # des copies de dépôts : elles se refont
    assert not (cible / "maison/.config/jarvis/cle.txt").exists()
    assert [p.name for p in (cible / "core/data/users/local").iterdir()] == ["memories.json"]  # pas les visages
    with pytest.raises(S.SauvegardeErreur):
        S.restaurer(d, cible)  # jamais par-dessus un dossier qui contient déjà quelque chose


def test_archive_tronquee_refusee(maison: Path, tmp_path: Path) -> None:
    """Ce qui arrivait à chaque extinction : l'archive coupée en route."""
    d = S.sauver("20261219-120000")
    a = d / S.ARCHIVE
    a.write_bytes(a.read_bytes()[: a.stat().st_size // 2])
    with pytest.raises(S.SauvegardeErreur):
        S.verifier(d)
    with pytest.raises(S.SauvegardeErreur):
        S.restaurer(d, tmp_path / "rendu")
    assert not (tmp_path / "rendu").exists()


def test_copie_interrompue_ne_compte_pas(maison: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bonne = S.sauver("20261219-120000")

    def coupee(*a: object, **k: object) -> None:
        raise OSError("plus de place")

    monkeypatch.setattr(tarfile.TarFile, "add", coupee)
    with pytest.raises(OSError):
        S.sauver("20261220-120000")
    assert S.terminees() == [bonne] and [p.name for p in S.SAUVEGARDES.iterdir() if p.is_dir()] == [bonne.name]


def test_base_abimee_signalee(maison: Path) -> None:
    p = maison / ".local/share/jarvis/memoire/index.sqlite3"
    p.write_bytes(b"pas une base" * 500)
    with pytest.raises(S.SauvegardeErreur, match="index.sqlite3"):
        S.sauver("20261219-120000")
    assert S.terminees() == []


def test_menage_ne_touche_que_ses_copies(maison: Path) -> None:
    for ancien in ("20261106-114334", "jarvis-modules-20261106"):
        (S.SAUVEGARDES / ancien).mkdir(parents=True)
    for i in range(S.GARDER + 2):
        S.sauver(f"202612{10 + i}-120000")
    assert len(S.terminees()) == S.GARDER and S.terminees()[0].name == f"202612{11 + S.GARDER}-120000"
    assert (S.SAUVEGARDES / "20261106-114334").is_dir() and (S.SAUVEGARDES / "jarvis-modules-20261106").is_dir()


def test_a_faire_selon_l_age(maison: Path) -> None:
    assert S.age_h() is None and S.a_faire() and not S.dernier_etat()[0]
    d = S.sauver()
    assert not S.a_faire() and S.dernier_etat()[0]
    t = d.joinpath(S.MANIFESTE).stat().st_mtime
    assert S.a_faire(t + (S.CHAQUE_H + 1) * 3600)
    assert not S.dernier_etat(t + (S.TROP_VIEUX_H + 1) * 3600)[0]


def test_en_ligne_de_commande(maison: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert S.main([]) == 0 and S.main(["--verifier"]) == 0
    assert S.main(["--restaurer", str(tmp_path / "rendu")]) == 0
    assert (tmp_path / "rendu/maison").is_dir() and "vérifiée" in capsys.readouterr().out
