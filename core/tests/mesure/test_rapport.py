"""Le rapport des mesures (brique B18 du moteur) : `mesure/rapport.py` et la commande `jarvis mesures`.

- les centiles ; une ligne par modèle, par origine, par outil (un outil garde sa ligne quand son serveur change) ;
- les tours internes ne sont pas jugés ; la période borne le rapport ;
- le rapport ne montre jamais le texte d'une demande ;
- la commande, par le vrai point d'entrée (`cli.main`), sur des journaux écrits dans un dossier personnel jetable.
Les données sont inventées.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core import cli
from jarvis_core.mesure import qualite as Q
from jarvis_core.mesure import rapport as Ra
from jarvis_core.mesure import traces as T
from jarvis_core.mesure.traces import Outil, Tour

T0 = 1_800_000_000.0
SECRET = "phrase-que-le-rapport-ne-doit-pas-montrer"


def test_centile() -> None:
    assert Ra.centile([], 50) is None and Ra.centile([7.0], 90) == 7.0
    assert Ra.centile([4.0, 1.0, 3.0, 2.0], 50) == 2.5
    assert Ra.centile(list(map(float, range(1, 11))), 90) == pytest.approx(9.1)
    assert Ra.centile([1.0, 2.0], 0) == 1.0 and Ra.centile([1.0, 2.0], 100) == 2.0


def _tours() -> list[Tour]:
    def t(i: int, modele: str, origine: str, duree: int, cout: float, voix: float | None, **plus: Any) -> Tour:
        return Tour(ts=T0 + i * 600, session="s", demande=f"{SECRET} {i}", reponse="C'est fait.", modele=modele,
                    origine=origine, duree_ms=duree, cout=cout, voix_s=voix, relie_par="heure", **plus)  # fmt: skip

    tours = [
        t(0, "rapide", "voix", 1000, 0.01, 2.0, outils=[Outil("mcp__socle__lampe", resultat="ok")]),
        t(
            1,
            "rapide",
            "voix",
            3000,
            0.01,
            4.0,
            outils=[
                Outil("mcp__desktop__lampe", resultat="ok"),
                Outil("mcp__desktop__lampe", resultat="erreur : hors ligne"),
            ],
        ),
        t(2, "gros", "clavier", 9000, 0.10, None, outils=[Outil("WebSearch", resultat="trois résultats")]),
        t(3, "gros", "clavier", 5000, 0.20, None),
        Tour(
            ts=T0 + 2000, session="s", demande="[Consigne interne du brief] étape", reponse="", modele="gros", cout=1.0
        ),
    ]
    tours[3].reponse = ""  # resté sans réponse : raté
    return Q.noter(tours)


def _rapport() -> dict[str, Any]:
    return Ra.rapport(_tours(), jours=1, maintenant=T0 + 3600)


def test_ensemble_et_tours_internes() -> None:
    r = _rapport()
    assert (r["tours"], r["internes"]) == (5, 1)
    e = r["ensemble"]
    assert (e["tours"], e["rates"], e["douteux"]) == (4, 1, 1)
    assert e["duree_p50_s"] == 4.0 and e["voix_p50_s"] == 3.0
    assert e["cout_usd"] == pytest.approx(0.32) and e["cout_moyen_usd"] == pytest.approx(0.08), (
        "le tour interne ne compte pas"
    )
    assert r["relies"] == {"heure": 4, "rien": 1}
    assert r["signaux"] == {Q.OUTIL: 1, Q.SANS_REPONSE: 1}


def test_par_modele_et_par_origine() -> None:
    r = _rapport()
    par = {x["nom"]: x for x in r["par_modele"]}
    assert (par["rapide"]["tours"], par["rapide"]["douteux"], par["rapide"]["duree_p50_s"]) == (2, 1, 2.0)
    assert (par["gros"]["tours"], par["gros"]["rates"], par["gros"]["voix_p50_s"]) == (2, 1, None)
    assert [x["nom"] for x in r["par_origine"]] == ["voix", "clavier"]


def test_par_outil_le_serveur_ne_compte_pas() -> None:
    par = {x["nom"]: x for x in _rapport()["par_outil"]}
    assert set(par) == {"lampe", "WebSearch"}
    assert (par["lampe"]["tours"], par["lampe"]["appels"], par["lampe"]["en_erreur"]) == (2, 3, 1)
    assert (par["WebSearch"]["appels"], par["WebSearch"]["en_erreur"]) == (1, 0)
    assert Ra.nom_court("mcp__socle__lampe") == "lampe" and Ra.nom_court("WebSearch") == "WebSearch"


def test_la_periode_borne_le_rapport() -> None:
    assert Ra.rapport(_tours(), jours=1, maintenant=T0 + 100)["tours"] == 1, "rien de ce qui vient après"
    assert Ra.rapport(_tours(), jours=1, maintenant=T0 + 86400 + 700)["tours"] == 3, "ni de ce qui est trop vieux"
    vide = Ra.rapport(_tours(), jours=1, maintenant=T0 - 10)
    assert vide["tours"] == 0 and "Aucun tour" in Ra.texte(vide)


def test_le_rapport_ne_montre_pas_les_demandes() -> None:
    r = _rapport()
    clair = Ra.texte(r)
    assert SECRET not in clair and SECRET not in json.dumps(r, ensure_ascii=False)
    for attendu in ("Par modèle", "Par origine", "Par outil", "rapide", "lampe", "25,0 %"):
        assert attendu in clair


# ── La commande ───────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def maison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un dossier personnel jetable avec trois tours dans ses journaux, datés de maintenant."""
    import time

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_ETAT", str(tmp_path / ".local/state/jarvis"))
    s = T.Sources()
    assert tmp_path in s.fil.parents, "les chemins par défaut suivent le dossier personnel"
    s.fil.mkdir(parents=True)
    s.consommation.parent.mkdir(parents=True)
    t = time.time() - 600
    fil = [
        {
            "ts": t,
            "session": "s",
            "demande": "quelle est la météo",
            "reponse": "Il fait beau.",
            "outils": [{"nom": "mcp__maison__weather", "resultat": "20 °C"}],
        },
        {"ts": t + 20, "session": "s", "demande": "non, pour demain", "reponse": "Demain, pluie.", "outils": []},
        {"ts": t + 300, "session": "s", "demande": "merci", "reponse": "Avec plaisir.", "outils": []},
    ]
    (s.fil / "2026-01-01.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in fil), encoding="utf-8")
    conso = [{"t": x["ts"], "modele": "modele-d-essai", "duree_ms": 2000, "tours": 1, "cout_tour": 0.01} for x in fil]
    s.consommation.write_text("\n".join(json.dumps(x) for x in conso), encoding="utf-8")
    return tmp_path


def test_commande_jarvis_mesures(maison: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["mesures", "--jours", "1", "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["tours"] == 3 and r["ensemble"]["rates"] == 1 and r["signaux"] == {Q.CONTESTE: 1}
    assert [x["nom"] for x in r["par_modele"]] == ["modele-d-essai"] and r["par_outil"][0]["nom"] == "weather"
    assert not T.base_par_defaut().exists(), "le rapport n'écrit rien"
    assert cli.main(["mesures"]) == 0
    clair = capsys.readouterr().out
    assert "3 tours" in clair and "météo" not in clair


def test_commande_cherche(maison: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["mesures", "--cherche", "METEO"]) == 0
    sortie = capsys.readouterr().out
    assert "quelle est la météo" in sortie and Q.RATE in sortie and sortie.count("\n") == 1
    assert T.base_par_defaut().exists() and T.base_par_defaut().stat().st_mode & 0o777 == 0o600
    assert cli.main(["mesures", "--cherche", "introuvable"]) == 0
    assert "Aucun tour" in capsys.readouterr().out


def test_commande_sans_journaux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("JARVIS_ETAT", str(tmp_path / ".local/state/jarvis"))
    assert cli.main(["mesures"]) == 0
    assert "Aucun tour" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["mesures", "--jours", "0"])
