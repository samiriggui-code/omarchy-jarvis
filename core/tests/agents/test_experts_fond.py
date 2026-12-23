"""Les experts EN FOND seulement (`cerveau.experts_fond`, 19/12) : ils travaillent dans les missions des automatisations
et les « lancer maintenant » de la page, jamais dans la conversation ; un expert coupé dans `[experts]` est refusé."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from jarvis_core.agents import delegation
from jarvis_core.automatisation import execution as E
from jarvis_core.automatisation import modele as Mo
from jarvis_core.brain import evenements, missions
from jarvis_core.socle.securite import garde


def _config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, texte: str) -> None:
    from jarvis_core.socle.config import config

    f = tmp_path / "jarvis.toml"
    f.write_text(texte, encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(f))
    monkeypatch.delenv("JARVIS_EXPERTS", raising=False)
    monkeypatch.delenv("JARVIS_EXPERTS_FOND", raising=False)
    config.recharger_si_change()


@pytest.fixture(autouse=True)
def _propre(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "automatisations"))
    monkeypatch.setenv("JARVIS_MISSIONS_DIR", str(tmp_path / "missions"))
    monkeypatch.setattr(evenements, "JOURNAL", tmp_path / "evenements.jsonl")
    garde.reset()
    yield
    garde.reset()


def test_tout_coupe_par_defaut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "")
    assert not delegation.fond_actif()
    assert "coupés" in delegation.refus_fond("veille")


def test_en_fond_seulement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n\n[experts]\nvente = false\n")
    assert delegation.fond_actif()
    assert delegation.refus_fond("veille") == ""
    assert "coupé" in delegation.refus_fond("vente")
    assert "inconnu" in delegation.refus_fond("personne")
    # La conversation, elle, ne les voit pas : l'outil Agent n'est pas offert.
    assert not delegation.actif()
    assert delegation.options_sdk(["mcp__socle__weather"]) == (None, [])


def test_la_page_suit_la_meme_regle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.surfaces import reglages_automatisations as RA

    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n\n[experts]\nvente = false\n")
    assert RA.refus_expert("veille") == ""
    assert "coupé" in RA.refus_expert("vente")


def test_une_automatisation_vers_un_expert_coupe_est_refusee(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n\n[experts]\nvente = false\n")

    async def jamais() -> Any:
        raise AssertionError("aucune mission ne doit partir")

    monkeypatch.setattr(missions, "pret", jamais)
    a = Mo.Automatisation(
        id=Mo.nouvel_id(),
        declencheur="cron:0 7 * * 1",
        action=Mo.Action(Mo.PHRASE, texte="le point sur les ventes", expert="vente"),
    )
    issue, detail = asyncio.run(E.executer(a, manuel=True))
    assert issue == Mo.REFUSEE
    assert "coupé" in detail


def test_une_automatisation_vers_un_expert_allume_part_en_mission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n")
    lancees: list[tuple[str, str, str, str]] = []

    class G:
        def lancer(self, titre: str, consigne: str, origine: str = "", expert: str = "") -> Any:
            lancees.append((titre, consigne, origine, expert))
            return type("M", (), {"id": "m1"})()

    async def pret() -> Any:
        return G()

    monkeypatch.setattr(missions, "pret", pret)
    a = Mo.Automatisation(
        id=Mo.nouvel_id(),
        declencheur="cron:0 7 * * 1",
        action=Mo.Action(Mo.PHRASE, texte="les nouveautés de la semaine", expert="veille"),
    )
    assert asyncio.run(E.executer(a, manuel=True)) == (Mo.LANCEE, "m1")
    assert len(lancees) == 1 and lancees[0][2] == f"automatisation:{a.id}"
    assert lancees[0][3] == "veille"  # la mission sait à qui elle est confiée : ses outils seulement


# ── Le chemin des automatisations aligné sur les outils de l'expert (feuille de route, priorité critique) ───────────
DELEGATION = {"Agent", "Task", "mission", "orchestrateur", "automatisations", "routines", "hermes", "studio"}


def _options(expert: str) -> Any:
    m = missions.Mission(id="m-essai", titre="essai", consigne="essai", expert=expert)
    return missions.options_mission(m)


def _courts(opts: Any) -> set[str]:
    return {o.rsplit("__", 1)[-1] for o in opts.allowed_tools}


def test_une_mission_veille_n_a_pas_la_maison(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n")
    sans = _courts(_options(""))
    assert "house_devices" in sans  # une mission de Jarvis la lit…
    veille = _courts(_options("veille"))
    assert "house_devices" not in veille  # …pas une mission de la veille
    assert {"WebSearch", "WebFetch"} <= veille
    from jarvis_core.agents import chargeur

    assert veille <= set(chargeur.charger().experts["veille"].outils)


def test_une_mission_assistant_lit_ses_outils_de_lecture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n")
    from jarvis_core.agents import chargeur

    siens = set(chargeur.charger().experts["assistant"].outils)
    attendus = (siens & set(missions.outils_mission("assistant"))) - missions.SORTIES_INTERDITES_PRIVEE
    assert {"note_read", "note_search", "mails_lire", "agenda_lire"} <= attendus
    courts = _courts(_options("assistant"))
    assert attendus <= courts
    assert courts <= siens
    assert "Read" not in courts  # pas dans son agent.toml : pas chargé


def test_jamais_de_delegation_imbriquee(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "[cerveau]\nexperts_fond = true\n")
    for eid in ("", "veille", "assistant", "dev", "informatique"):
        opts = _options(eid)
        assert not (_courts(opts) & DELEGATION), eid
        assert {"Agent", "Task", "Bash", "Write"} <= set(opts.disallowed_tools)


def test_experts_coupes_rien_ne_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _config(tmp_path, monkeypatch, "")
    g = missions.Gestionnaire(lambda opts: None)
    with pytest.raises(missions.MissionRefusee):
        g.lancer("essai", "les nouveautés", expert="veille")
    assert g.liste() == []
    # Coupé après coup (mission reprise après un redémarrage) : aucun outil du tout.
    opts = _options("veille")
    assert not [o for o in opts.allowed_tools if o.startswith("mcp__")] and opts.tools == []
