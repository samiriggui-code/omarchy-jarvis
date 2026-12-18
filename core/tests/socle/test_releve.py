"""La relève quand Claude ne répond pas (14/12) : conversation, missions, artefacts, atelier. Sans réseau."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis_core.socle.moteur import moteur as M
from jarvis_core.socle.moteur import releve


class _Faux(M.Moteur):
    def __init__(self, nom: str, panne: str = "") -> None:
        super().__init__()
        self.nom, self.panne, self.appels = nom, panne, 0

    async def repondre(self, demande: str, *, consigne: str) -> str:
        self.appels += 1
        if self.panne:
            raise M.MoteurIndisponible(self.panne)
        return f"réponse de {self.nom}"


@pytest.fixture(autouse=True)
def _sans_limite(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.brain import limite_usage

    monkeypatch.setattr(limite_usage, "jusqu_a", lambda: None)
    monkeypatch.setattr(M, "cerveau_actif", lambda: {"nom": "", "modele": "", "libelle": ""})
    for nom in ("JARVIS_BASCULE", "JARVIS_CHAINE", "JARVIS_GROK_MODEL", "JARVIS_MISTRAL_MODEL"):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setenv("XAI_API_KEY", "cle-grok")
    monkeypatch.setenv("MISTRAL_API_KEY", "cle-mistral")


@pytest.mark.parametrize("panne", ["limite", "sans crédit", "clé absente", "réponse vide", "bloqué"])
@pytest.mark.parametrize("premier", ["grok", "claude"])
def test_chaque_panne_passe_au_cerveau_suivant(premier: str, panne: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JARVIS_MOTEUR", premier)
    second = "claude" if premier == "grok" else "grok"
    b = M.MoteurBascule(_Faux(premier, panne), _Faux(second))
    assert asyncio.run(b.repondre("x", consigne="")) == f"réponse de {second}"


def test_compte_en_limite_n_ecarte_pas_la_cle_d_api(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from jarvis_core.brain import limite_usage

    monkeypatch.setattr(limite_usage, "jusqu_a", lambda: time.time() + 600)
    api, compte, grok = _Faux("claude-api", "bloqué"), _Faux("claude"), _Faux("grok")
    assert asyncio.run(M.MoteurBascule(api, compte, grok).repondre("x", consigne="")) == "réponse de grok"
    assert (api.appels, compte.appels) == (1, 0)


def _outil(nom: str, vus: list[Any]) -> Any:
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        vus.append(args)
        return {"content": [{"type": "text", "text": "fait"}]}

    return SimpleNamespace(name=nom, description=nom, input_schema={"type": "object", "properties": {}}, handler=handler)


def _appel(nom: str, args: str = "{}") -> dict[str, Any]:
    return {"content": "", "tool_calls": [{"id": "a", "function": {"name": nom, "arguments": args}}]}


def test_grok_en_panne_mistral_ecrit(monkeypatch: pytest.MonkeyPatch) -> None:
    def http(url: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        if "x.ai" in url:
            raise M.MoteurIndisponible("limite")
        return {"content": "texte de mistral"}

    monkeypatch.setattr(M, "_http_compatible", http)
    assert releve.completer("x") == "texte de mistral"


def test_un_outil_refuse_par_la_garde_n_est_pas_lance() -> None:
    reponses = [_appel("interdit"), _appel("permis"), {"content": "compte rendu"}]
    f = SimpleNamespace(message=lambda *_a: reponses.pop(0))
    vus: list[Any] = []

    async def garde(entree: dict[str, Any], *_a: Any) -> dict[str, Any]:
        if entree["tool_name"].endswith("__interdit"):
            return {"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": "non"}}
        return {}

    rendu = asyncio.run(
        releve.travailler(f, system="", prompt="", outils=[_outil("interdit", vus), _outil("permis", vus)], garde=garde, tours=5)  # type: ignore[arg-type]
    )
    assert rendu == "compte rendu" and len(vus) == 1


def test_la_vraie_garde_connait_les_outils_de_la_releve() -> None:
    from jarvis_core.socle.securite import garde

    assert asyncio.run(releve.refus_garde(garde.crochet(garde.PLANIFIE), "note_search", {"query": "x"})) == ""
    assert asyncio.run(releve.refus_garde(garde.crochet(garde.PLANIFIE), "power", {"action": "poweroff"})) != ""


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bwrap absent")
def test_le_codeur_reste_dans_son_projet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.dev.sessions import studio_codeur as S

    monkeypatch.setenv("SECRET_BIDON", "valeur-bidon")
    projet = Path.home() / ".cache" / f"jarvis-test-{tmp_path.name}" / "projet"
    projet.mkdir(parents=True)
    try:

        def lancer(cmd: str, **k: Any) -> str:
            return S._exec_outil(projet, "run_command", {"command": cmd}, lecture_seule=False, **k)

        lancer("echo x > ../evade; echo y > dedans")
        assert (projet / "dedans").exists() and not (projet.parent / "evade").exists()
        assert "valeur-bidon" not in lancer("env")
        assert "code=0" not in lancer("ls ~/.ssh ~/.config ~/.claude")
        assert "code=0" in lancer("git init -q . && git add . && git commit -qm essai")
        assert "code=0" not in lancer("echo z > z && git add z && git commit -qm non", protege=True)
        assert "erreur" in S._exec_outil(projet, "write_file", {"path": ".git/hooks/pre-commit", "content": "x"}, lecture_seule=False)
    finally:
        shutil.rmtree(projet.parent)


def test_question_sur_un_modele_ordinaire_va_au_cerveau() -> None:
    from jarvis_core.desktop import fastpath as F

    regle = next(r for r, f in F._rules() if f.__name__ == "cerveau_qui")
    for phrase in ("quel est le modèle de ma voiture ?", "quel modèle de téléphone me conseilles-tu", "demande à Claude ou à Grok"):
        assert not regle.fullmatch(F._fold(phrase)), phrase
    for phrase in ("quel est ton cerveau ?", "which brain are you using?", "are you Claude or Grok?", "tu es Claude ou Grok ?"):
        assert regle.fullmatch(F._fold(phrase)), phrase
