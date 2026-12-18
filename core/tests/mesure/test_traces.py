"""Les traces (brique B17 du moteur) : `mesure/traces.py`.

- les chemins lus sont ceux des modules qui écrivent les journaux ;
- trois journaux reliés par l'heure (à moins de la fenêtre), chaque ligne servant une seule fois ;
- reliés par l'identifiant quand ils le portent, même loin dans le temps, et jamais par l'heure avec la ligne d'un autre ;
- les conversations importées sont écartées, une ligne abîmée ne fait rien tomber ;
- de bout en bout avec les vrais écrivains ; la base : droits, remplacement d'un coup, recherche sans accents.
Les données sont inventées : aucun texte du vrai fil.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.mesure import traces as T

T0 = 1_800_000_000.0


def tour_fil(ts: float, demande: str = "allume la lampe", **plus: Any) -> dict[str, Any]:
    return {"ts": ts, "session": "s1", "qui": "Essai", "origine": "", "demande": demande, "reponse": "C'est fait.",
            "outils": [], **plus}  # fmt: skip


def conso(t: float, modele: str = "modele-rapide", **plus: Any) -> dict[str, Any]:
    return {
        "t": t,
        "modele": modele,
        "duree_ms": 1500,
        "tours": 2,
        "entree": 10,
        "sortie": 20,
        "cout_tour": 0.002,
        **plus,
    }


def lat(t: float, origine: str = "voix", **plus: Any) -> dict[str, Any]:
    return {"t": t, "origine": origine, "transcription": 0.4, "reflexion": 1.2, "voix": 1.9, **plus}


def test_chemins_des_modules_qui_ecrivent() -> None:
    from jarvis_core.brain import fil
    from jarvis_core.desktop import agent
    from jarvis_core.socle.moteur import agent_sdk

    s = T.Sources()
    assert (s.fil, s.consommation, s.latence) == (fil.ROOT, agent_sdk.USAGE_LOG, agent.LATENCE)


def test_relie_par_l_heure() -> None:
    [t] = T.relier([tour_fil(T0)], [conso(T0 - 0.3)], [lat(T0 + 0.5, "clavier")])
    assert (t.modele, t.duree_ms, t.tours_sdk, t.cout) == ("modele-rapide", 1500, 2, 0.002)
    assert (t.origine, t.voix_s, t.reflexion_s) == ("clavier", 1.9, 1.2)
    assert t.relie_par == "heure" and t.jour


def test_trop_loin_pas_relie() -> None:
    [t] = T.relier([tour_fil(T0)], [conso(T0 + T.FENETRE_S + 0.5)], [lat(T0 - T.FENETRE_S - 0.5)])
    assert t.modele == "" and t.voix_s is None and t.relie_par == ""


def test_une_ligne_ne_sert_qu_une_fois() -> None:
    """Deux tours à une seconde d'écart, deux lignes de consommation : chacun la sienne, la plus proche."""
    a, b = T.relier(
        [tour_fil(T0), tour_fil(T0 + 1.0)], [conso(T0 + 0.1, "premier"), conso(T0 + 1.1, "second")], []
    )  # fmt: skip
    assert (a.modele, b.modele) == ("premier", "second")
    seul_a, seul_b = T.relier([tour_fil(T0), tour_fil(T0 + 1.0)], [conso(T0 + 0.4, "unique")], [])
    assert [seul_a.modele, seul_b.modele].count("unique") == 1


def test_relie_par_l_identifiant_meme_loin() -> None:
    fil = [tour_fil(T0, tour="aaa"), tour_fil(T0 + 100, tour="bbb")]
    a, b = T.relier(fil, [conso(T0 + 100.2, "pour-bbb", tour="bbb"), conso(T0 + 30, "pour-aaa", tour="aaa")], [])
    assert (a.id, a.modele, a.relie_par) == ("aaa", "pour-aaa", "id")
    assert (b.modele, b.relie_par) == ("pour-bbb", "id")


def test_la_ligne_d_un_autre_tour_n_est_pas_prise_par_l_heure() -> None:
    [t] = T.relier([tour_fil(T0, tour="aaa")], [conso(T0 + 0.1, tour="zzz")], [])
    assert t.modele == "" and t.relie_par == ""


def test_identifiant_en_double_le_plus_proche() -> None:
    """Un tour interne du cerveau peut porter l'identifiant du tour d'avant : la ligne la plus proche est la bonne."""
    [t] = T.relier(
        [tour_fil(T0, tour="aaa")], [conso(T0 + 60, "interne", tour="aaa"), conso(T0 - 0.2, "le-bon", tour="aaa")], []
    )
    assert t.modele == "le-bon"


def test_origine_du_fil_de_la_latence_ou_de_la_garde() -> None:
    fil = [
        tour_fil(T0, origine="moteur:autre"),
        tour_fil(T0 + 10, provenance="distant"),
        tour_fil(T0 + 20, provenance="voix"),
    ]
    a, b, c = T.relier(fil, [], [lat(T0, "voix"), lat(T0 + 20, "tablette")])
    assert (a.origine, b.origine, c.origine) == ("moteur:autre", "distant", "tablette")


def test_conversations_importees_ecartees() -> None:
    fil = [tour_fil(T0, origine=T.ORIGINE_IMPORT), tour_fil(T0 + 5), {"demande": "sans heure"}]
    assert [t.ts for t in T.relier(fil, [], [])] == [T0 + 5]


def test_journal_abime_ou_absent(tmp_path: Path) -> None:
    f = tmp_path / "journal.jsonl"
    f.write_text('{"t": 1}\nceci n\'est pas du JSON\n[1, 2]\n\n{"t": 2}\n', encoding="utf-8")
    assert T.lire_lignes(f) == [{"t": 1}, {"t": 2}]
    assert T.lire_lignes(tmp_path / "absent.jsonl") == [] and T.lire_fil(tmp_path / "absent") == []
    assert T.charger(T.Sources(tmp_path / "a", tmp_path / "b", tmp_path / "c")) == []


def test_de_bout_en_bout_avec_les_vrais_ecrivains(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """La chaîne des canaux tire l'identifiant ; le fil, la consommation et la latence l'écrivent ; les traces relient."""
    from jarvis_core import canaux
    from jarvis_core.brain import fil
    from jarvis_core.desktop import agent
    from jarvis_core.socle.moteur import agent_sdk
    from jarvis_core.socle.securite import garde
    from jarvis_core.socle.util import tour

    s = T.Sources(tmp_path / "fil", tmp_path / "usage.jsonl", tmp_path / "latence.jsonl")
    monkeypatch.setenv("JARVIS_TRACES", "1")
    monkeypatch.setenv("JARVIS_FIL", "1")
    monkeypatch.setattr(fil, "ROOT", s.fil)
    monkeypatch.setattr(agent_sdk, "USAGE_LOG", s.consommation)
    monkeypatch.setattr(agent, "LATENCE", s.latence)
    try:
        for phrase in ("allume la lampe du bureau", "éteins-la"):
            canaux.entrer(canaux.adaptateurs.voix(phrase))
            msg = SimpleNamespace(
                usage={"input_tokens": 3, "output_tokens": 5}, duration_ms=900, num_turns=1, total_cost_usd=0.0
            )
            agent_sdk._log_usage("modele-d-essai", msg, "api", tour.etiquette())
            fil.noter_tour(phrase, "C'est fait.", [{"nom": "lampe", "resultat": "ok"}], qui="Essai")
            agent._noter_latence({"origine": "voix", "voix": 1.1, **agent._tour_etiquette()})
        fil.vider()
        premier, second = T.charger(s)
    finally:
        garde.reset()
        tour.reset()
    assert premier.id and second.id and premier.id != second.id
    assert (premier.relie_par, premier.modele, premier.voix_s, premier.origine) == ("id", "modele-d-essai", 1.1, "voix")
    assert [o.nom for o in second.outils] == ["lampe"] and second.demande == "éteins-la"


# ── La base ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _tours() -> list[T.Tour]:
    fil = [
        tour_fil(
            T0, "Quelle est la météo à Béjaïa ?", outils=[{"nom": "weather", "entree": "{}", "resultat": "20 °C"}]
        ),
        tour_fil(T0 + 60, 'Cherche "le résumé" du match', tour="bbb"),
        tour_fil(T0 + 120, "Éteins la télé du salon"),
    ]
    return T.relier(fil, [conso(T0), conso(T0 + 60, tour="bbb")], [lat(T0)])


def test_base_ecrite_d_un_coup_et_fermee(tmp_path: Path) -> None:
    base = T.construire(_tours(), tmp_path / "etat" / "traces.db")
    assert base.stat().st_mode & 0o777 == 0o600
    assert [p.name for p in base.parent.iterdir()] == ["traces.db"], "rien ne traîne à côté"
    db = sqlite3.connect(base)
    assert db.execute("SELECT count(*), sum(nb_outils) FROM tours").fetchone() == (3, 1)
    assert db.execute("SELECT nom, erreur FROM outils").fetchall() == [("weather", 0)]
    db.close()
    T.construire(_tours()[:1], base)
    assert len(T.chercher("meteo", base)) == 1 and T.chercher("tele", base) == [], "reconstruite, pas complétée"


def test_recherche_sans_accents_ni_syntaxe(tmp_path: Path) -> None:
    base = T.construire(_tours(), tmp_path / "traces.db")
    assert [x["demande"] for x in T.chercher("METEO bejaia", base)] == ["Quelle est la météo à Béjaïa ?"]
    assert len(T.chercher("fait", base)) == 3, "la réponse est cherchée aussi"
    assert [x["id"] for x in T.chercher('"le résumé" OR', base)] == [], "« OR » est un mot comme un autre"
    assert [x["id"] for x in T.chercher('resume" match', base)] == ["bbb"], "un guillemet ne casse rien"
    assert T.chercher("   ", base) == [] and T.chercher("introuvable", base) == []
    assert [x["demande"] for x in T.chercher("la", base, limite=1)] == ["Éteins la télé du salon"], (
        "le plus récent d'abord"
    )


def test_base_par_defaut_dans_l_etat_de_jarvis() -> None:
    assert T.base_par_defaut().parent == T.Sources().consommation.parent


def test_valeurs_bizarres_dans_les_journaux() -> None:
    [t] = T.relier([tour_fil(T0, outils="pas une liste")], [conso(T0, duree_ms="vite", tours=True, cout_tour=None)], [])
    assert t.outils == [] and t.duree_ms is None and t.tours_sdk is None and t.cout is None
    assert json.dumps(T.asdict(t))  # tout est sérialisable
