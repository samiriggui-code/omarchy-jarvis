"""19/12 (C1) : une panne de cerveau au milieu d'un tour ne fait plus rejouer au suivant les actions déjà parties.

Avant : MoteurBascule repassait la demande entière au cerveau suivant, qui refaisait l'envoi, la bascule d'appareil,
le rappel. Des lectures seules peuvent être refaites sans dommage : la relève reste permise.
"""

from __future__ import annotations

import asyncio
from typing import Any

from jarvis_core.socle.moteur import moteur as mo


class _Tombe(mo.Moteur):
    nom = "premier"

    def __init__(self, outil: str) -> None:
        super().__init__()
        self.outil = outil

    async def repondre(self, demande: str, *, consigne: str) -> str:
        if self.on_tool is not None:
            self.on_tool(self.outil, {})
        raise mo.MoteurIndisponible("surcharge (HTTP 429 : at capacity)")


class _Releve(mo.Moteur):
    nom = "second"

    def __init__(self) -> None:
        super().__init__()
        self.appels = 0

    async def repondre(self, demande: str, *, consigne: str) -> str:
        self.appels += 1
        return "fait par le second"


def _tour(outil: str) -> tuple[str, _Releve, list[str]]:
    vus: list[str] = []
    second = _Releve()
    chaine = mo.MoteurBascule(_Tombe(outil), second)
    chaine.on_tool = lambda nom, args: vus.append(nom)
    texte = asyncio.run(chaine.repondre("allume la télé du salon", consigne=""))
    return texte, second, vus


def test_pas_de_releve_apres_une_action() -> None:
    texte, second, vus = _tour("mcp__maison__house_command")
    assert second.appels == 0  # rien n'est rejoué
    assert "house_command" in texte and "premier" in texte
    assert vus == ["mcp__maison__house_command"]  # le bureau voit toujours passer l'outil


def test_releve_permise_apres_une_lecture() -> None:
    texte, second, _ = _tour("weather")
    assert second.appels == 1 and texte == "fait par le second"


def test_le_rappel_du_bureau_est_rendu_apres_le_tour() -> None:
    chaine = mo.MoteurBascule(_Tombe("weather"), _Releve())
    rappel: Any = lambda nom, args: None  # noqa: E731
    chaine.on_tool = rappel
    asyncio.run(chaine.repondre("x", consigne=""))
    assert all(m.on_tool is rappel for m in chaine.moteurs)


# ── local seulement (19/12) ───────────────────────────────────────────────────────────────────────────────────────
class _Nomme(_Releve):
    def __init__(self, nom: str) -> None:
        super().__init__()
        self.nom = nom


def test_local_seulement_n_appelle_aucun_cerveau_en_ligne() -> None:
    claude, local = _Nomme("claude"), _Nomme("local")
    chaine = mo.MoteurBascule(claude, local)
    with mo.en_local():
        assert asyncio.run(chaine.repondre("ma fille a de la fièvre", consigne="")) == "fait par le second"
    assert claude.appels == 0 and local.appels == 1
    asyncio.run(chaine.repondre("x", consigne=""))  # hors du bloc : la chaîne habituelle reprend
    assert claude.appels == 1


def test_local_seulement_sans_cerveau_local_ne_part_pas_dehors(monkeypatch: Any) -> None:
    claude = _Nomme("claude")
    chaine = mo.MoteurBascule(claude, _Nomme("grok"))
    monkeypatch.setenv("JARVIS_LOCAL_SEULEMENT", "1")  # le réglage, pour tout Jarvis
    assert asyncio.run(chaine.repondre("x", consigne="")) == mo.AUCUN_LOCAL
    assert claude.appels == 0


def test_local_seulement_coupe_la_releve_hors_conversation(monkeypatch: Any) -> None:
    from jarvis_core.socle.moteur import releve

    monkeypatch.setenv("MISTRAL_API_KEY", "factice")
    assert releve.fournisseurs()
    with mo.en_local():
        assert releve.fournisseurs() == []


# ── consommation des cerveaux hors Claude (19/12) ─────────────────────────────────────────────────────────────────────
def test_un_tour_de_mistral_laisse_sa_ligne_de_consommation(tmp_path: Any, monkeypatch: Any) -> None:
    import json

    from jarvis_core import usage
    from jarvis_core.socle.moteur import agent_sdk

    journal = tmp_path / "usage.jsonl"
    monkeypatch.setattr(agent_sdk, "USAGE_LOG", journal)
    monkeypatch.setattr(usage, "_USAGE_LOG", str(journal))
    monkeypatch.setattr(usage, "_credit_cache", (0.0, None))
    monkeypatch.setattr(mo, "memoriser", lambda *a, **k: None)
    monkeypatch.setattr(mo, "contexte_recent", lambda *a, **k: "")
    monkeypatch.setenv("JARVIS_MISTRAL_MODEL", "mistral-test")

    class _Mistral(mo.MoteurMistral):
        appel = staticmethod(lambda cle, modele, messages, outils: "Il fait beau.")  # type: ignore[assignment]

        def _cle(self) -> str:
            return "factice"

        def _avec_outils(self) -> bool:
            return False

    assert asyncio.run(_Mistral(repli=None).repondre("météo ?", consigne="")) == "Il fait beau."
    ligne = json.loads(journal.read_text(encoding="utf-8"))
    assert ligne["voie"] == "mistral" and ligne["modele"] == "mistral-test" and ligne["duree_ms"] >= 0
    credit = usage.credit_api()
    assert credit is None or credit.get("appels", 0) == 0  # le crédit Anthropic ne la compte pas


# ── GPT par l'API OpenAI (19/12), coupé tant que la clé et le modèle manquent ───────────────────────────────────────
def test_gpt_indisponible_sans_cle_ni_modele(monkeypatch: Any) -> None:
    import pytest

    monkeypatch.setattr(mo, "_cle_env", lambda nom: "")
    monkeypatch.delenv("JARVIS_OPENAI_MODEL", raising=False)
    with pytest.raises(mo.MoteurIndisponible, match="clé absente"):
        asyncio.run(mo.MoteurOpenAI(repli=None).repondre("x", consigne=""))
    monkeypatch.setattr(mo, "_cle_env", lambda nom: "factice" if nom == "OPENAI_API_KEY" else "")
    with pytest.raises(mo.MoteurIndisponible, match="modèle absent"):
        asyncio.run(mo.MoteurOpenAI(repli=None).repondre("x", consigne=""))


def test_gpt_repond_avec_le_modele_choisi(monkeypatch: Any, tmp_path: Any) -> None:
    from jarvis_core.socle.moteur import agent_sdk

    monkeypatch.setattr(agent_sdk, "USAGE_LOG", tmp_path / "u.jsonl")
    monkeypatch.setattr(mo, "_cle_env", lambda nom: "factice" if nom == "OPENAI_API_KEY" else "")
    monkeypatch.setenv("JARVIS_OPENAI_MODEL", "gpt-test")
    monkeypatch.setattr(mo, "memoriser", lambda *a, **k: None)
    monkeypatch.setattr(mo, "contexte_recent", lambda *a, **k: "")
    vus: list[tuple[str, str]] = []

    def appel(cle: str, modele: str, messages: list[Any], outils: list[Any]) -> Any:
        vus.append((modele, messages[0]["role"]))
        return "Bonjour."

    monkeypatch.setattr(mo.MoteurOpenAI, "appel", staticmethod(appel))
    monkeypatch.setattr(mo.MoteurOpenAI, "_avec_outils", lambda self: False)
    assert "gpt" in mo._ADAPTATEURS
    assert asyncio.run(mo.MoteurOpenAI(repli=None).repondre("salut", consigne="")) == "Bonjour."
    assert vus == [("gpt-test", "system")]
