"""Le journal chaîné de la garde (brique B10 du moteur) : `socle/securite/journal.py`.

- coupé par défaut : rien n'est écrit ;
- allumé : chaque appel qui passe par le crochet de la garde laisse une ligne (autorisé ou refusé, avec la raison) ;
- jamais les paramètres d'un appel, seulement leur empreinte ;
- la chaîne : une ligne retirée, modifiée, déplacée ou ajoutée à la main se voit, et à quelle ligne ;
- elle continue d'un fichier à l'autre quand le journal tourne, et après un redémarrage (relue sur le disque) ;
- `jarvis etat` la relit.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.securite import journal as J
from jarvis_core.socle.util import _proc

G = garde
SECRET = "mot-de-passe-qui-ne-doit-pas-apparaitre"


@pytest.fixture(autouse=True)
def fichier(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    f = tmp_path / "garde.jsonl"
    monkeypatch.setenv("JARVIS_JOURNAL_CHAINE_CHEMIN", str(f))
    monkeypatch.delenv("JARVIS_JOURNAL_CHAINE", raising=False)
    monkeypatch.setattr(_proc, "_child", lambda: False)
    critique.reset()
    owner_gate.reset()
    G.reset()
    J.reset()
    yield f
    G.reset()
    J.reset()


@pytest.fixture
def allume(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_JOURNAL_CHAINE", "1")


def appel(outil: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    return asyncio.run(G.crochet()({"tool_name": outil, "tool_input": args or {}}, None, None))


def lignes(f: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]


def ecrire_lignes(f: Path, ls: list[dict[str, Any]]) -> None:
    f.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in ls), encoding="utf-8")


def test_coupe_rien_n_est_ecrit(fichier: Path) -> None:
    assert not J.actif()
    appel("WebSearch", {"query": "météo"})
    assert not fichier.exists()


def test_chaque_decision_de_la_garde(allume: None, fichier: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    G.fixer_origine(G.VOIX, "voix")
    appel("WebSearch", {"query": SECRET})
    monkeypatch.setattr(_proc, "_child", lambda: True)
    assert appel(G.PALAIS)  # refusé : un enfant parle
    ok, refuse = lignes(fichier)
    assert (ok["outil"], ok["decision"], ok["origine"], ok["niveau"]) == ("WebSearch", G.AUTORISER, G.VOIX, "lecture")
    assert ok["tour"] and "raison" not in ok
    assert (refuse["decision"], refuse["raison"]) == (G.REFUSER, G.TEXTE_PALAIS[: J.RAISON_MAX])
    assert SECRET not in fichier.read_text(encoding="utf-8"), "jamais les paramètres"
    assert ok["args"] == J.empreinte_args({"query": SECRET}) and len(ok["args"]) == 16
    assert fichier.stat().st_mode & 0o777 == 0o600
    assert J.verifier(fichier) == J.Bilan(2, True)


def test_mission_et_acces_mcp_disent_leur_origine(allume: None, fichier: Path) -> None:
    asyncio.run(G.crochet(G.PLANIFIE)({"tool_name": "WebSearch", "tool_input": {}}, None, None))
    G.journaliser("list_apps", {}, G.Verdict(G.AUTORISER, "lecture"), G.IA)
    assert [x["origine"] for x in lignes(fichier)] == [G.PLANIFIE, G.IA]


def test_la_chaine(allume: None, fichier: Path) -> None:
    for i in range(5):
        appel("WebSearch", {"query": f"q{i}"})
    ls = lignes(fichier)
    assert ls[0]["avant"] == J.DEPART and all(b["avant"] == a["empreinte"] for a, b in zip(ls, ls[1:], strict=False))
    assert J.verifier(fichier) == J.Bilan(5, True)


@pytest.mark.parametrize(
    ("abimer", "rupture", "raison"),
    [
        (lambda ls: ls[:2] + ls[3:], 3, "manque"),  # une ligne retirée au milieu
        (lambda ls: ls[1:], 1, "manque"),  # la première retirée
        (lambda ls: [ls[0], ls[2], ls[1], *ls[3:]], 2, "manque"),  # deux lignes échangées
        (lambda ls: [*ls[:2], {**ls[2], "decision": "autoriser", "outil": "terminal"}, *ls[3:]], 3, "modifiée"),
        (lambda ls: [*ls, {**ls[-1], "outil": "ajoutée à la main"}], 6, "manque"),  # recopiée en fin
    ],
)
def test_une_alteration_se_voit(allume: None, fichier: Path, abimer: Any, rupture: int, raison: str) -> None:
    for i in range(5):
        appel("WebSearch", {"query": f"q{i}"})
    ecrire_lignes(fichier, abimer(lignes(fichier)))
    b = J.verifier(fichier)
    assert not b.intacte and b.rupture == rupture and raison in b.raison


def test_ligne_illisible(allume: None, fichier: Path) -> None:
    appel("WebSearch")
    with fichier.open("a", encoding="utf-8") as f:
        f.write("pas du JSON\n")
    assert J.verifier(fichier) == J.Bilan(2, False, 2, "ligne illisible")


def test_journal_absent_intact(fichier: Path) -> None:
    assert J.verifier(fichier) == J.Bilan(0, True)


def test_la_chaine_continue_apres_un_redemarrage(allume: None, fichier: Path) -> None:
    appel("WebSearch", {"query": "avant"})
    J.reset()  # le Core redémarre : plus rien en mémoire
    appel("WebSearch", {"query": "après"})
    a, b = lignes(fichier)
    assert b["avant"] == a["empreinte"] and J.verifier(fichier).intacte


def test_la_chaine_continue_d_un_fichier_a_l_autre(
    allume: None, fichier: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(J, "TAILLE_MAX", 1)  # tourne dès la deuxième ligne
    appel("WebSearch", {"query": "un"})
    appel("WebSearch", {"query": "deux"})
    tourne = fichier.with_name(fichier.name + ".1")
    [ancienne], [nouvelle] = lignes(tourne), lignes(fichier)
    assert nouvelle["avant"] == ancienne["empreinte"]
    assert J.verifier(fichier) == J.Bilan(1, True)
    J.reset()
    appel("WebSearch", {"query": "trois"})  # relue sur le disque après un redémarrage, fichier tourné compris
    assert J.verifier(fichier).intacte


def test_un_journal_en_panne_ne_bloque_pas_la_garde(
    allume: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pas-un-dossier").write_text("x", encoding="utf-8")
    monkeypatch.setenv("JARVIS_JOURNAL_CHAINE_CHEMIN", str(tmp_path / "pas-un-dossier" / "garde.jsonl"))
    assert appel("WebSearch") == {}, "l'appel passe quand même"


def test_jarvis_etat(allume: None, fichier: Path) -> None:
    from jarvis_core import cli

    appel("WebSearch")
    e = cli.etat_journal_garde()
    assert (e["actif"], e["lignes"], e["intacte"], e["fichier"]) == (True, 1, True, str(fichier))
    assert "1 lignes, chaîne intacte" in cli.afficher({"journal_garde": e})
    ecrire_lignes(fichier, [{**lignes(fichier)[0], "outil": "autre"}])
    assert "CHAÎNE ROMPUE à la ligne 1" in cli.afficher({"journal_garde": cli.etat_journal_garde()})


def test_reglage_declare() -> None:
    from jarvis_core.socle.config import config as C

    r = C.reglage("securite.journal_chaine")
    assert r is not None and r.env == "JARVIS_JOURNAL_CHAINE" and r.defaut is False
