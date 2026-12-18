"""Les signes de réussite d'un tour (brique B16 du moteur) : `mesure/qualite.py` et `qualite.toml`.

- chaque signe : contesté, redit, coupé, outil en erreur, panne, sans réponse ;
- « non » n'est pas une contestation quand Jarvis venait de poser une question, ni quand la suite dit que tout va bien ;
- la demande suivante ne compte que dans la même session et dans le délai ;
- un tour interne (consigne que le Core s'envoie, clic) n'est pas jugé ;
- l'issue : un signe franc suffit pour « raté », les signes faibles donnent « douteux » ;
- le fichier livré se lit ; un fichier faux rend des règles sans mots, qui ne relèvent que les signes sûrs.
Les phrases sont inventées ; les délais et les mots sont lus dans le module.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.mesure import qualite as Q
from jarvis_core.mesure.traces import Outil, Tour

R = Q.REGLES
T0 = 1_800_000_000.0


def tour(ts: float, demande: str, reponse: str = "C'est fait.", **plus: Any) -> Tour:
    return Tour(ts=ts, session=plus.pop("session", "s1"), demande=demande, reponse=reponse, **plus)


def signes(avant: Tour, apres: Tour | None = None, coupures: list[float] | None = None) -> list[str]:
    tours = Q.noter([avant, *([apres] if apres else [])], coupures)
    return tours[0].signaux


def test_rien_a_signaler() -> None:
    a = tour(T0, "allume la lampe")
    assert signes(a, tour(T0 + 20, "merci, et la météo ?")) == [] and a.issue == Q.SANS_SIGNAL


@pytest.mark.parametrize(
    "suite", ["non, pas celle-là", "Non pas ça", "mais non !", "c'est faux", "Je t'ai dit le salon", "ça marche pas"]
)
def test_conteste(suite: str) -> None:
    a = tour(T0, "allume la lampe")
    assert signes(a, tour(T0 + 15, suite)) == [Q.CONTESTE] and a.issue == Q.RATE


def test_non_apres_une_question_est_une_reponse() -> None:
    a = tour(T0, "lance le film", "Je le lance sur la télé du salon ?")
    assert signes(a, tour(T0 + 10, "non, sur la tablette")) == []
    b = tour(T0, "lance le film", "Je le lance sur la télé du salon ?")
    assert signes(b, tour(T0 + 10, "je t'ai dit la tablette")) == [Q.CONTESTE], "un reproche reste un reproche"


@pytest.mark.parametrize("suite", ["non merci", "Non c'est bon", "non c parfait, merci", "non rien"])
def test_non_tout_va_bien(suite: str) -> None:
    assert signes(tour(T0, "allume la lampe"), tour(T0 + 10, suite)) == []


def test_non_merci_mais_un_mot_qui_commence_pareil() -> None:
    """« non c'est bonjour » n'est pas « non c'est bon » : l'exception se lit par mots entiers."""
    assert Q.CONTESTE in signes(tour(T0, "dis bonsoir"), tour(T0 + 10, "non c'est bonjour qu'il fallait dire"))


def test_redit() -> None:
    a = tour(T0, "ouvre la calculatrice du bureau")
    assert signes(a, tour(T0 + 12, "Ouvre la calculatrice du bureau !")) == [Q.REDIT] and a.issue == Q.DOUTEUX
    court = "x" * (R.repetition_min - 1)
    assert signes(tour(T0, court), tour(T0 + 5, court)) == [], "une demande très courte redite ne dit rien"
    assert signes(tour(T0, "ouvre la calculatrice du bureau"), tour(T0 + 12, "éteins la télé du salon")) == []


def test_la_suite_ne_compte_que_dans_la_session_et_le_delai() -> None:
    assert signes(tour(T0, "allume la lampe"), tour(T0 + R.suite_s + 1, "non, pas ça")) == []
    assert signes(tour(T0, "allume la lampe"), tour(T0 + 10, "non, pas ça", session="autre")) == []
    assert signes(tour(T0, "allume la lampe"), tour(T0 + R.suite_s - 1, "non, pas ça")) == [Q.CONTESTE]


def test_le_contexte_entre_crochets_n_est_pas_la_phrase() -> None:
    a = tour(T0, "[Voix reconnue : Essai (adulte du foyer).] allume la lampe")
    b = tour(T0 + 10, "[Demande faite DEPUIS la tablette « Essai ».] non, pas celle-là")
    assert signes(a, b) == [Q.CONTESTE]
    assert Q.phrase("[Un contexte.] [Un autre.]  Éteins  TOUT ") == "eteins tout"
    assert Q.phrase_lisible("[Un contexte.] Éteins  tout") == "Éteins tout"
    assert Q.phrase("[seulement un contexte]") == "[seulement un contexte]"


def test_coupe() -> None:
    a = tour(T0, "raconte-moi la journée", duree_ms=4000)
    assert signes(a, None, [T0 + 5]) == [Q.COUPE] and a.issue == Q.DOUTEUX
    assert signes(tour(T0, "x" * 20, duree_ms=4000), None, [T0 - 3]) == [Q.COUPE], (
        "la voix en flux parle avant la fin du tour"
    )
    assert signes(tour(T0, "x" * 20, duree_ms=4000), None, [T0 - 30]) == [], "avant le tour : ce n'est pas lui"
    assert signes(tour(T0, "x" * 20), None, [T0 + R.coupure_s + 1]) == []
    assert signes(tour(T0, "x" * 20), tour(T0 + 10, "y" * 20), [T0 + 12]) == [], (
        "après la demande suivante : c'est l'autre"
    )


def test_journal_de_la_voix_celui_qui_l_ecrit() -> None:
    from jarvis_core.boucle import journal_voix

    assert Q.journal_voix_par_defaut() == journal_voix.path()


def test_coupures_lues_dans_le_journal_de_la_voix(tmp_path: Path) -> None:
    lignes = [
        {"t": T0 + 9, "ev": Q.FIN_DE_PAROLE, Q.COUPEE: True},
        {"t": T0 + 3, "ev": Q.FIN_DE_PAROLE, Q.COUPEE: True},
        {"t": T0 + 4, "ev": Q.FIN_DE_PAROLE, Q.COUPEE: False},
        {"t": T0 + 5, "ev": "pipecat_interruption", "coupure": True},
        {"t": "hier", "ev": Q.FIN_DE_PAROLE, Q.COUPEE: True},
    ]
    assert Q.heures_des_coupures(lignes) == [T0 + 3, T0 + 9]
    import json

    journal = tmp_path / "voix.jsonl"
    journal.write_text("\n".join(json.dumps(x) for x in lignes), encoding="utf-8")
    [t] = Q.noter_depuis_les_journaux([tour(T0, "raconte-moi la journée")], journal)
    assert t.signaux == [Q.COUPE]
    [t] = Q.noter_depuis_les_journaux([tour(T0, "raconte-moi la journée")], tmp_path / "absent.jsonl")
    assert t.signaux == []


@pytest.mark.parametrize(
    "resultat",
    ["RIEN N'EST FAIT : le module est coupé", "IMPOSSIBLE À DISTANCE", "refusé par le protocole", "Input validation error",
     "<tool_use_error>Error", "fenêtre introuvable (aucune)", "code 1 cp: impossible", "Erreur : délai dépassé"],
)  # fmt: skip
def test_outil_en_erreur(resultat: str) -> None:
    a = tour(T0, "fais-le", outils=[Outil("essai", resultat=resultat)])
    assert signes(a) == [Q.OUTIL] and a.issue == Q.DOUTEUX


@pytest.mark.parametrize("resultat", ["aucun téléchargement en cours", "code 0 tout va bien", "lampe allumée", ""])
def test_outil_qui_a_marche(resultat: str) -> None:
    assert signes(tour(T0, "fais-le", outils=[Outil("essai", resultat=resultat)])) == []


def test_outil_en_erreur_dit_par_le_journal() -> None:
    assert signes(tour(T0, "fais-le", outils=[Outil("essai", resultat="lampe allumée", erreur=True)])) == [Q.OUTIL]


def test_panne_et_sans_reponse() -> None:
    assert R.panne, "le fichier livré dit à quoi ressemble la réponse de panne"
    a = tour(T0, "quelle heure est-il", R.panne[0].capitalize() + " mon moteur de raisonnement pour le moment.")
    assert signes(a) == [Q.PANNE] and a.issue == Q.RATE
    b = tour(T0, "quelle heure est-il", "   ")
    assert signes(b) == [Q.SANS_REPONSE] and b.issue == Q.RATE


def test_plusieurs_signes_le_franc_l_emporte() -> None:
    a = tour(T0, "allume la lampe du salon", outils=[Outil("essai", resultat="erreur : hors ligne")])
    assert set(signes(a, tour(T0 + 10, "non, toujours pas"), [T0 + 3])) == {Q.OUTIL, Q.CONTESTE, Q.COUPE}
    assert a.issue == Q.RATE
    assert Q.issue([Q.REDIT, Q.COUPE]) == Q.DOUTEUX and Q.issue([]) == Q.SANS_SIGNAL


@pytest.mark.parametrize(
    "demande", ["[Consigne interne du brief, étape 3/21 — ne la lis pas] …", "▸ La vidéo est terminée."]
)
def test_tour_interne_pas_juge(demande: str) -> None:
    a = tour(T0, demande, "")
    assert signes(a, tour(T0 + 5, "non, pas ça")) == [] and a.issue == Q.INTERNE


def test_une_consigne_interne_ne_conteste_ni_ne_redit() -> None:
    a = tour(T0, "fais-moi le brief du matin")
    assert signes(a, tour(T0 + 5, "[Consigne interne du brief] non : passe à la suite")) == []


def test_fichier_livre_lisible() -> None:
    r = Q.charger_regles()
    assert r == R
    assert r.conteste and r.conteste_hors_question and r.conteste_sauf and r.outil_debuts and r.outil_motifs
    assert all(x == x.lower() for x in (*r.conteste, *r.conteste_sauf, *r.panne)), "comparés sans majuscules"
    assert 0 < r.repetition <= 1 and r.suite_s > r.coupure_s > 0


@pytest.mark.parametrize(
    "contenu",
    ["pas du toml", "[conteste]\ndebuts = [3]\n", "[fenetres]\nsuite_s = -1\n", "[fenetres]\nrepetition_min = 0\n",
     "[outil_en_erreur]\nmotifs = ['(']\n", "[panne]\ndebuts = 'texte'\n"],
)  # fmt: skip
def test_fichier_faux(tmp_path: Path, contenu: str) -> None:
    f = tmp_path / "qualite.toml"
    f.write_text(contenu, encoding="utf-8")
    with pytest.raises(ValueError):
        Q.charger_regles(f)
    r = Q.regles_ou_defauts(f)
    assert r == Q.Regles() and Q.regles_ou_defauts(tmp_path / "absent.toml") == Q.Regles()
    # Sans mots : plus de « contesté » ni de « panne », mais les signes sûrs restent.
    a, b = tour(T0, "allume la lampe du salon", "   "), tour(T0 + 5, "non, pas ça")
    assert Q.noter([a, b], [], r)[0].signaux == [Q.SANS_REPONSE]
    assert Q.outil_en_erreur("quoi que ce soit", True, r) and not Q.outil_en_erreur("erreur", False, r)
