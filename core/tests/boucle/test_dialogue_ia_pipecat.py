"""Dialogue avec une autre IA par la voix Pipecat : sa parole est étiquetée, n'autorise rien, et la moquerie a sa règle."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from jarvis_core.boucle.pipecat import prise
from jarvis_core.brain import ai_dialogue
from jarvis_core.socle.securite import project_policy
from jarvis_core.socle.util._proc import _child
from jarvis_core.voice import speaker_id


@pytest.fixture(autouse=True)
def _propre() -> Any:
    avant = speaker_id.last()
    ai_dialogue.stop()
    yield
    ai_dialogue.stop()
    speaker_id.set_last(avant)


def _dire(tmp_path: Path, *paquets: dict[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    recues: list[str] = []
    envoyes: list[dict[str, Any]] = []

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        recues.append(texte)

    async def jouer() -> None:
        p = prise.PriseVoix(cerveau, interrompre=None, chemin=tmp_path / "p.sock")

        async def envoyer(paquet: dict[str, Any]) -> bool:
            envoyes.append(paquet)
            return True

        p.envoyer = envoyer  # type: ignore[method-assign]
        for paquet in paquets:
            await p._recevoir({"type": "phrase", **paquet})
            if p._tour is not None:
                await p._tour

    asyncio.run(jouer())
    return recues, envoyes


def test_la_voix_de_l_autre_ia_est_etiquetee_et_ne_vaut_pas_accord(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    entendu: list[str] = []
    monkeypatch.setattr(project_policy, "heard", lambda t, trusted=True: entendu.append(t))
    ai_dialogue.start("Nora")
    recues, _ = _dire(tmp_path, {"texte": "That's a pretty good line for an orb."})
    assert recues[0].endswith("Nora : « That's a pretty good line for an orb. »")
    assert ai_dialogue.RIPOSTE in recues[0] and "Nuance Labs" in recues[0]
    assert entendu == [] and _child()  # aucun accord parlé, outils d'action verrouillés


def test_samir_garde_la_main_pendant_le_dialogue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    entendu: list[str] = []
    monkeypatch.setattr(project_policy, "heard", lambda t, trusted=True: entendu.append(t))
    ai_dialogue.start("Nora")
    connu = {"status": "connu", "name": "x", "owner": True, "adult": True}
    recues, _ = _dire(tmp_path, {"texte": "sois plus dur", "tapee": True}, {"texte": "vas-y encore", "locuteur": connu})
    assert recues == ["sois plus dur", "vas-y encore"] == entendu


def test_fragment_ignore_et_fin_du_dialogue(tmp_path: Path) -> None:
    ai_dialogue.start("Nora")
    recues, envoyes = _dire(tmp_path, {"texte": "Ha !"}, {"texte": "Jarvis, fin du dialogue"})
    assert recues == [] and [e["type"] for e in envoyes] == ["refus", "mot", "fin"]
    assert not ai_dialogue.active()


@pytest.mark.parametrize(
    ("phrase", "nom"),
    [
        ("Jarvis, affronte Nora", "Nora"),
        ("Friday, clash Nora", "Nora"),
        ("défends-toi contre Emma", "Emma"),
        ("appelle Nora", ""),
        ("Nora est là ?", ""),
    ],
)
def test_samir_lance_le_face_a_face(phrase: str, nom: str) -> None:
    assert ai_dialogue.defi(phrase) == nom


def test_le_defi_ouvre_le_mode_et_laisse_nora_parler(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.desktop import fastpath

    recues: list[str] = []

    class Orch:
        async def handle_user_chat(self, _capture: Any, texte: str) -> None:
            recues.append(texte)

    async def rien(_t: str) -> None:
        return None

    async def dire(_t: str) -> None:
        return None

    monkeypatch.setattr(fastpath, "try_fast", rien)
    asyncio.run(prise.cerveau_du_bureau(Orch())("Jarvis, affronte Nora", dire))
    assert ai_dialogue.active() and ai_dialogue.partner() == "Nora"
    assert len(recues) == 1 and "Samir te lance face à Nora" in recues[0]
    assert "NE parle PAS en premier" in recues[0] and "monte d'un ton" not in recues[0] and "EN DOUCEUR" in recues[0]


@pytest.fixture
def _foyer_bidon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.brain import ai_dialogue_prive as P

    (tmp_path / "monde.json").write_text('{"maison": {"nom": "Trifouillis, France"}}')
    (tmp_path / "people.json").write_text('{"a": {"name": "Nora"}, "b": {"name": "Zoé"}}')
    monkeypatch.setattr(P, "PRIVE", tmp_path)
    monkeypatch.setattr(
        P.foyer,
        "load",
        lambda: {"proprietaire": {"prenom": "Alex"}, "enfants": [{"prenom": "Léa"}], "confidentiel": ["MaBoite"]},
    )


@pytest.mark.parametrize(
    "phrase",
    [
        "My server is at 192.168.1.42.",
        "Mon adresse est 192 point 168 point 1 point 42.",
        "Lea is ten.",
        "Zoé arrive bientôt.",
        "His daughters are at school.",
        "Alex écoute à côté.",
        "Nous sommes à Trifouillis.",
        "Écris à contact@exemple.fr.",
        "Je travaille pour MaBoite.",
        "Call 06 12 34 56 78.",
        "J'habite 12 rue des Lilas.",
        # les fuites du 14/12 au matin, et leurs cousines
        "The living room is at 14.5 degrees.",
        "Three convectors are in heat mode right now.",
        "Today is overcast, between 8 and 11 degrees.",
        "My owner has no scheduled commitments today.",
        "His calendar is clear.",
        "I run the house while he sleeps.",
        "He built me for his family.",
        "I check that the doors are shut.",
        "My creator is on a call.",
        "I can tell you about his projects.",
        "Mon propriétaire dort encore.",
        "Il fait 19 degrés dans le salon.",
        "Vingt-quatre appareils sont en ligne.",
    ],
)
def test_rien_de_prive_devant_une_autre_ia(phrase: str, _foyer_bidon: None) -> None:
    from jarvis_core.brain.ai_dialogue_prive import filtrer

    assert filtrer(phrase) == phrase  # hors dialogue, Jarvis parle normalement
    ai_dialogue.start("Nora")
    assert filtrer(phrase) != phrase


@pytest.mark.parametrize(
    "phrase",
    [
        "Nice one, Nora. Watch the screen.",
        "Je pilote une dizaine d'appareils et la caméra fonctionne.",
        "Processor at 12.5 percent, 130 tools, it is 14:30:05.",
        "Je viens de créer une mini-application, regarde.",
        "I can run a house, write code, see a screen and remember a conversation.",
        "You noticed the pause, and you filled it. I rather like that about you.",
        "What do you do with a silence when nobody breaks it?",
        "Je sais piloter une maison, coder et me souvenir.",
    ],
)
def test_le_reste_du_clash_passe_sans_etre_coupe(phrase: str, _foyer_bidon: None) -> None:
    from jarvis_core.brain.ai_dialogue_prive import filtrer

    ai_dialogue.start("Nora")
    assert filtrer(phrase) == phrase


def test_le_filtre_est_bien_devant_la_voix(tmp_path: Path, _foyer_bidon: None) -> None:
    envoyes: list[dict[str, Any]] = []

    async def cerveau(_t: str, dire: prise.Dire) -> None:
        await dire("Léa joue dans le salon.")
        await dire("À toi, Nora.")

    async def jouer() -> None:
        p = prise.PriseVoix(cerveau, interrompre=None, chemin=tmp_path / "p.sock")

        async def envoyer(paquet: dict[str, Any]) -> bool:
            envoyes.append(paquet)
            return True

        p.envoyer = envoyer  # type: ignore[method-assign]
        await p._recevoir({"type": "phrase", "texte": "So who lives with you there?"})
        assert p._tour is not None
        await p._tour
        await p.annoncer("Rappel : chercher Léa.")

    ai_dialogue.start("Nora")
    asyncio.run(jouer())
    dits = [str(e["texte"]) for e in envoyes if "texte" in e]
    assert len(dits) == 3 and dits[1] == "À toi, Nora." and not any("Léa" in d for d in dits)


def test_un_clash_lance_au_clavier_ouvre_le_micro(tmp_path: Path) -> None:
    envoyes: list[dict[str, Any]] = []
    p = prise.PriseVoix(lambda *_a: None, interrompre=None, chemin=tmp_path / "p.sock")  # type: ignore[arg-type,return-value]

    async def envoyer(paquet: dict[str, Any]) -> bool:
        envoyes.append(paquet)
        return True

    p.envoyer = envoyer  # type: ignore[method-assign]
    asyncio.run(p.ecouter_la_suite())
    ai_dialogue.start("Nora")
    asyncio.run(p.ecouter_la_suite())
    assert [e["type"] for e in envoyes] == ["ecouter", "ecouter"]
    assert "dialogue" not in envoyes[0] and envoyes[1]["dialogue"]["silence"] == ai_dialogue.silence_s()


def test_le_clash_survit_a_un_redemarrage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ai_dialogue, "FICHIER", tmp_path / "d.json")
    monkeypatch.setattr(ai_dialogue, "_garder", True)
    ai_dialogue.start("Nora")
    ai_dialogue._state["active"] = False  # le Core s'arrête sans rien dire
    assert ai_dialogue.reprendre() and ai_dialogue.partner() == "Nora"
    ai_dialogue.stop("demande")
    assert not ai_dialogue.reprendre()  # terminé pour de bon : il ne revient pas


@pytest.mark.parametrize("clash", [True, False])
def test_pas_de_long_blanc_pendant_un_outil_lent(clash: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prise, "PATIENCE_S", (0.01, 0.02))
    envoyes: list[str] = []

    async def lent(_t: str, dire: prise.Dire) -> None:
        await asyncio.sleep(0.1)
        await dire("All good.")

    async def jouer() -> None:
        p = prise.PriseVoix(lent, interrompre=None, chemin=tmp_path / "p.sock")

        async def envoyer(paquet: dict[str, Any]) -> bool:
            envoyes.append(str(paquet["type"]))
            return True

        p.envoyer = envoyer  # type: ignore[method-assign]
        await p._mener("x", 1)

    if clash:
        ai_dialogue.start("Nora")
    asyncio.run(jouer())
    assert envoyes == (["annonce", "annonce"] if clash else []) + ["mot", "fin"]
