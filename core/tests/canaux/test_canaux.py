"""La chaîne unique des canaux (chantier « Jarvis structuré », étape 8c) : `jarvis_core/canaux/`.

- chaque porte (adaptateur) donne la même origine que la garde connaît pour son canal, et `entrer` fait EXACTEMENT les
  appels que la porte faisait elle-même avant (signaler la distance, fixer l'origine : mêmes sources, même ordre) ;
- un expéditeur non reconnu ne va pas jusqu'au cerveau ; une origine inconnue reste DISTANT ;
- par un vrai point d'entrée (un bot Telegram dont seul l'envoi HTTP est remplacé) : la même réponse qu'avant pour un
  message simulé, et une action critique refusée « impossible à distance » pendant ce tour ;
- la page du téléphone passe par la chaîne sans fixer l'origine elle-même (le tour du téléphone le fait).
Aucun message réel n'est envoyé : `_appel` (le seul accès au réseau du bot) est remplacé.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core import canaux
from jarvis_core.agents import roles
from jarvis_core.canaux import adaptateurs as A
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.util import _proc

G = garde
CRITIQUE = "vps"  # un outil dont une action est critique (lue dans le registre ci-dessous)
CRITIQUE_ARGS = {"action": sorted(G.actions_critiques(CRITIQUE))[0]}
PROPRIO = "4242"  # identifiant factice du propriétaire du bot


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(_proc, "_child", lambda: False)
    critique.reset()
    owner_gate.reset()
    G.reset()
    yield
    critique.reset()
    owner_gate.reset()
    G.reset()


# ── identité → origine ───────────────────────────────────────────────────────────────────────────────────────────────
PORTES = {
    "telegram": A.messagerie("telegram", "Telegram"),
    "discord": A.messagerie("discord", "Discord"),
    "telephone": A.telephone("bonjour", "appareil-test"),
    "tablette": A.tablette(),
    "passerelle": A.passerelle("atelier"),
    "satellite": A.satellite("pi-salon"),
    "hud": A.hud(),
    "clavier": A.clavier(),
    "voix": A.voix(),
}


@pytest.mark.parametrize("nom", sorted(PORTES))
def test_origine_de_chaque_porte_est_celle_de_la_garde(nom: str) -> None:
    m = PORTES[nom]
    assert m.canal == nom
    assert canaux.origine(m) == G.origine_de(m.canal)


def test_les_portes_distantes_ne_sont_jamais_sur_place() -> None:
    sur_place = {n for n, m in PORTES.items() if canaux.origine(m) in G.SUR_PLACE}
    assert sur_place == {"hud", "clavier", "voix"}
    assert canaux.origine(PORTES["telegram"]) == canaux.origine(PORTES["discord"]) == G.DISTANT


def test_origine_inconnue_ou_inventee_reste_distante() -> None:
    assert canaux.origine(canaux.Message("pigeon-voyageur", "x")) == G.DISTANT
    assert canaux.origine(canaux.Message("hud", "x", origine="administrateur")) == G.DISTANT


def test_role_du_foyer() -> None:
    assert canaux.role(PORTES["telegram"]) == roles.PROPRIETAIRE
    assert canaux.role(PORTES["telephone"]) == roles.PROPRIETAIRE
    assert canaux.role(canaux.Message("telegram", "x", identite=canaux.Identite(verifiee=False))) is None


# ── entrer() fait les appels d'avant, à l'identique ───────────────────────────────────────────────────────────────────
# Ce que chaque porte appelait elle-même avant l'étape 8c (messageries/socle.py, desktop/agent.py, tablette.py,
# salon_gateway.py, ws/handlers/chat.py) : la référence à tenir.
AVANT = {
    "telegram": [("signaler", "Telegram"), ("fixer", G.DISTANT, "Telegram")],
    "discord": [("signaler", "Discord"), ("fixer", G.DISTANT, "Discord")],
    "telephone": [("signaler", "téléphone"), ("fixer", G.APPAREIL, "téléphone")],
    "tablette": [("signaler", "tablette"), ("fixer", G.APPAREIL, "tablette")],
    "passerelle": [("signaler", "session Claude atelier"), ("fixer", G.APPAREIL, "session Claude atelier")],
    "satellite": [("fixer", G.APPAREIL, "pi-salon")],
    "hud": [("fixer", G.LOCAL, "hud")],
    "clavier": [("fixer", G.LOCAL, "clavier")],
    "voix": [("fixer", G.VOIX, "voix")],
}


@pytest.mark.parametrize("nom", sorted(PORTES))
def test_entrer_fait_les_memes_appels_qu_avant(nom: str, monkeypatch: pytest.MonkeyPatch) -> None:
    appels: list[tuple[str, ...]] = []
    monkeypatch.setattr(critique, "signaler_distant", lambda s: appels.append(("signaler", s)))
    monkeypatch.setattr(G, "fixer_origine", lambda o, s="": appels.append(("fixer", o, s)))
    canaux.entrer(PORTES[nom])
    assert appels == AVANT[nom]


def test_satellite_sans_source_comme_avant(monkeypatch: pytest.MonkeyPatch) -> None:
    appels: list[tuple[str, ...]] = []
    monkeypatch.setattr(G, "fixer_origine", lambda o, s="": appels.append(("fixer", o, s)))
    canaux.entrer(A.satellite(None))
    assert appels == [("fixer", G.APPAREIL, "satellite")]


# ── recevoir() ────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_expediteur_non_reconnu_n_atteint_pas_le_cerveau() -> None:
    vus: list[str] = []

    async def cerveau(texte: str) -> str:
        vus.append(texte)
        return "jamais"

    m = canaux.Message("telegram", "fais quelque chose", "Telegram", canaux.Identite(verifiee=False), G.DISTANT)
    avant = G.origine_courante()
    r = asyncio.run(canaux.recevoir(m, cerveau))
    assert not r.traitee and r.texte == "" and vus == []
    assert G.origine_courante() == avant  # rien n'a été fixé


def test_recevoir_passe_le_texte_tel_quel_et_rend_la_reponse() -> None:
    async def cerveau(texte: str) -> str:
        assert G.origine_courante() == (G.DISTANT, "Telegram")
        return f"reçu : {texte}"

    r = asyncio.run(canaux.recevoir(A.messagerie("telegram", "Telegram", "quelle heure ?"), cerveau))
    assert (r.texte, r.origine, r.role, r.traitee) == ("reçu : quelle heure ?", G.DISTANT, roles.PROPRIETAIRE, True)


# ── Par un vrai point d'entrée : le bot Telegram, sans réseau ───────────────────────────────────────────────────────
def _bot(monkeypatch: pytest.MonkeyPatch, tour: Any) -> tuple[Any, list[tuple[str, dict[str, Any]]]]:
    from jarvis_core.messageries.telegram import Telegram

    monkeypatch.setenv("JARVIS_TELEGRAM_PROPRIETAIRE", PROPRIO)
    envoyes: list[tuple[str, dict[str, Any]]] = []

    class FauxTelegram(Telegram):
        async def _appel(self, methode: str, donnees: dict[str, Any], delai: float = 15.0) -> Any:
            envoyes.append((methode, donnees))
            return {"message_id": len(envoyes)}

    return FauxTelegram(tour), envoyes


def _maj(texte: str, ident: int = 1) -> dict[str, Any]:
    chat = {"id": int(PROPRIO), "type": "private"}
    return {
        "message": {"message_id": ident, "date": time.time(), "chat": chat, "from": {"id": int(PROPRIO)}, "text": texte}
    }


def test_meme_reponse_qu_avant_pour_un_message_simule(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.messageries.socle import decouper, nettoyer_sortant

    recus: list[str] = []
    origines: list[tuple[str, str]] = []
    reponse = "Il est **midi**. Le salon est éteint."

    async def tour(texte: str) -> str:
        recus.append(texte)
        origines.append(G.origine_courante())
        return reponse

    bot, envoyes = _bot(monkeypatch, tour)
    asyncio.run(bot.traiter(_maj("  quelle   heure est-il ? ")))
    textes = [d["text"] for m, d in envoyes if m == "sendMessage"]
    # Avant 8c : le texte replié, une demande DISTANTE « Telegram », la réponse nettoyée, découpée et rendue en HTML.
    assert recus == ["quelle heure est-il ?"]
    assert origines == [(G.DISTANT, "Telegram")]
    assert textes == [bot.rendre(m) for m in decouper(nettoyer_sortant(reponse), bot.limite)]
    assert textes == ["Il est <b>midi</b>. Le salon est éteint."]


def test_panne_du_cerveau_meme_excuse_qu_avant(monkeypatch: pytest.MonkeyPatch) -> None:
    async def tour(texte: str) -> str:
        raise RuntimeError("panne")

    bot, envoyes = _bot(monkeypatch, tour)
    asyncio.run(bot.traiter(_maj("bonjour")))
    assert [d["text"] for m, d in envoyes if m == "sendMessage"] == ["Un souci de mon côté, réessaie dans un instant."]
    assert G.origine_courante()[0] == G.DISTANT  # l'origine est fixée avant le cerveau, même s'il tombe


def test_action_critique_refusee_depuis_un_canal_distant(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pendant le tour d'un message Telegram, la garde refuse l'action critique, même juste après une phrase dite à la
    maison : la demande vient de loin."""
    assert G.niveau_appel(CRITIQUE, CRITIQUE_ARGS) == M.CRITIQUE
    verdicts: list[G.Verdict] = []

    async def tour(texte: str) -> str:
        verdicts.append(G.verdict_appel(CRITIQUE, CRITIQUE_ARGS))
        return "Je ne peux pas le faire d'ici."

    owner_gate.heard("bonjour Jarvis")  # une phrase sur place AVANT le message distant ne l'ouvre pas
    bot, _ = _bot(monkeypatch, tour)
    asyncio.run(bot.traiter(_maj("redémarre le serveur")))
    (v,) = verdicts
    assert v.decision == G.REFUSER and v.niveau == M.CRITIQUE
    assert v.raison == critique.texte_distant(f"l'action « {CRITIQUE_ARGS['action']} » de {CRITIQUE}", "Telegram")


# ── La page du téléphone (et les boutons ntfy) ───────────────────────────────────────────────────────────────────────
def test_telephone_meme_reponse_et_origine_laissee_au_tour(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.satellites.android import telephone

    monkeypatch.setattr(telephone, "appareil", lambda ip: "appareil-test")
    monkeypatch.setenv("JARVIS_TELEPHONE", "1")
    vus: list[tuple[str, tuple[str, str]]] = []

    async def tour(texte: str) -> str:
        vus.append((texte, G.origine_courante()))
        return "C'est noté."

    avant = G.origine_courante()
    code, _type, corps = asyncio.run(
        telephone.traiter(
            "POST",
            "/v1/telephone/dire",
            "100.64.0.9",
            {"texte": " note   du pain "},
            tour,
            entetes={"Content-Type": "application/json"},
        )
    )
    assert code == 200 and json.loads(corps) == {"ok": True, "reponse": "C'est noté."}
    # Comme avant : la page ne fixe pas l'origine, c'est le tour du téléphone qui le fait (après « je suis occupé »).
    assert vus == [("note du pain", avant)]


def test_telephone_appareil_inconnu_refuse_sans_cerveau(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.satellites.android import telephone

    monkeypatch.setattr(telephone, "appareil", lambda ip: None)
    monkeypatch.setenv("JARVIS_TELEPHONE", "1")

    async def tour(texte: str) -> str:
        raise AssertionError("le cerveau ne doit pas être appelé")

    code, _type, corps = asyncio.run(
        telephone.traiter(
            "POST",
            "/v1/telephone/dire",
            "192.0.2.1",
            {"texte": "bonjour"},
            tour,
            entetes={"Content-Type": "application/json"},
        )
    )
    assert code == 403 and json.loads(corps)["ok"] is False
