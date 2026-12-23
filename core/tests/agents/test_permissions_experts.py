"""Les permissions par expert (priorité 1, phase 2) : les mails et l'agenda sont à l'assistant seul, et ce qu'il lit ne
part ni chez un autre fournisseur, ni en mémoire, ni au téléphone, ni sur le web."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from jarvis_core.agents import chargeur, delegation
from jarvis_core.automatisation import execution as E
from jarvis_core.automatisation import modele as Mo
from jarvis_core.brain import evenements, memory_feed, missions
from jarvis_core.connexions.agenda import client as agenda
from jarvis_core.modules.communication.messages import mail_tools, ntfy_tools
from jarvis_core.modules.dev.sessions import missions_tools
from jarvis_core.socle.moteur import releve
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import contenu_externe, garde
from jarvis_core.socle.util import ui_hook

PRIVES = {"mails_lire", "agenda_lire"}
MARQUEUR = "ZEBRE-CONFIDENTIEL"


@pytest.fixture(autouse=True)
def _propre(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    from jarvis_core.socle.config import config

    f = tmp_path / "jarvis.toml"
    f.write_text("[cerveau]\nexperts_fond = true\n", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(f))
    monkeypatch.delenv("JARVIS_EXPERTS", raising=False)
    monkeypatch.delenv("JARVIS_EXPERTS_FOND", raising=False)
    config.recharger_si_change()
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "automatisations"))
    monkeypatch.setenv("JARVIS_MISSIONS_DIR", str(tmp_path / "missions"))
    monkeypatch.setenv("JARVIS_MISSIONS_INDEX", "0")
    monkeypatch.setattr(memory_feed, "JOURNAL", tmp_path / "memoire")
    monkeypatch.setattr(evenements, "JOURNAL", tmp_path / "evenements.jsonl")
    garde.reset()
    yield
    garde.reset()


def _mission(expert: str, **plus: Any) -> missions.Mission:
    return missions.Mission(id="m-essai", titre="essai", consigne="essai", expert=expert, **plus)


def _courts(expert: str) -> set[str]:
    return {o.rsplit("__", 1)[-1] for o in missions.options_mission(_mission(expert)).allowed_tools}


# ── Qui a droit à quoi ───────────────────────────────────────────────────────────────────────────────────────────────
def test_mails_et_agenda_a_l_assistant_seulement() -> None:
    assert not PRIVES & _courts("")
    for eid in chargeur.charger().experts:
        assert PRIVES & _courts(eid) == (PRIVES if eid == "assistant" else set()), eid


def test_un_expert_qui_cite_un_outil_reserve_ne_l_obtient_pas() -> None:
    assert not PRIVES & set(missions.outils_mission("veille"))
    assert not PRIVES & set(missions.outils_mission("inconnu"))


def test_les_lectures_de_chaque_expert() -> None:
    assert {"actus_lire", "monde_lire"} <= _courts("veille")
    assert {"diagnostic_lire", "machine_lire"} <= _courts("informatique")


def test_une_mission_privee_n_a_ni_web_ni_notes() -> None:
    siens = set(chargeur.charger().experts["assistant"].outils)
    sorties = {"WebSearch", "WebFetch", "note_write"}
    assert sorties <= siens  # il les garde en conversation
    assert not sorties & _courts("assistant")
    assert not {"WebSearch", "WebFetch"} & set(missions.options_mission(_mission("assistant")).tools or [])
    assert {"WebSearch", "WebFetch"} <= _courts("veille")
    assert "note_write" in _courts("")


def test_une_automatisation_ne_lit_pas_les_mails_sans_expert(monkeypatch: pytest.MonkeyPatch) -> None:
    def interdit(*a: Any, **k: Any) -> Any:
        raise AssertionError("la boîte a été ouverte")

    monkeypatch.setattr(mail_tools, "_imap", interdit)
    monkeypatch.setenv("JARVIS_GMAIL_USER", "x@example.org")
    monkeypatch.setenv("JARVIS_GMAIL_APP_PASSWORD", "faux")
    a = Mo.Automatisation(
        id=Mo.nouvel_id(),
        declencheur="cron:0 7 * * 1",
        action=Mo.Action(Mo.OUTIL, outil="mails_lire", arguments={"action": "inbox"}),
        destination=Mo.AUCUNE,
    )
    issue, detail = asyncio.run(E.executer(a, manuel=True))
    assert issue == Mo.REFUSEE and "assistant" in detail


def test_contenu_externe_connait_les_lectures() -> None:
    noms = {"mails_lire", "agenda_lire", "actus_lire", "monde_lire"}
    assert noms <= contenu_externe.charger_outils()
    assert all(M.fiche(nom) is not None for nom in noms)


# ── La relève : Claude en panne ──────────────────────────────────────────────────────────────────────────────────────
class ClientEnPanne:
    def __init__(self, options: Any) -> None:
        pass

    async def connect(self) -> None:
        raise RuntimeError("Claude ne répond pas")

    async def disconnect(self) -> None:
        pass


class FauxGrok:
    """Un fournisseur au bord du réseau : la vraie relève travaille avec lui, il note les outils qu'on lui offre."""

    nom = "grok"

    def __init__(self) -> None:
        self.offerts: list[set[str]] = []

    def message(self, messages: list[Any], outils: list[dict[str, Any]], delai: float) -> dict[str, Any]:
        self.offerts.append({o["function"]["name"] for o in outils})
        return {"content": "Compte rendu de relève."}


def _en_panne(expert: str, monkeypatch: pytest.MonkeyPatch) -> tuple[missions.Mission, FauxGrok]:
    grok = FauxGrok()
    monkeypatch.setattr(releve, "fournisseurs", lambda: [grok])

    async def rendu(m: missions.Mission) -> list[str]:
        return []

    async def go() -> missions.Mission:
        g = missions.Gestionnaire(ClientEnPanne, rendu)
        m = g.lancer("essai", "essai", expert=expert)
        await g._taches[m.id]
        return m

    return asyncio.run(go()), grok


def test_la_mission_de_l_assistant_n_est_jamais_relayee(monkeypatch: pytest.MonkeyPatch) -> None:
    m, grok = _en_panne("assistant", monkeypatch)
    assert grok.offerts == []
    assert m.etat == missions.ECHOUEE and "Claude ne répond pas" in m.erreur


def test_la_releve_garde_les_outils_de_l_expert(monkeypatch: pytest.MonkeyPatch) -> None:
    m, grok = _en_panne("veille", monkeypatch)
    assert m.etat == missions.TERMINEE
    assert grok.offerts == [set(delegation.outils_de_mission("veille")[0])]


def test_la_releve_sans_expert_n_a_pas_les_mails(monkeypatch: pytest.MonkeyPatch) -> None:
    m, grok = _en_panne("", monkeypatch)
    assert m.etat == missions.TERMINEE
    assert grok.offerts == [set(missions.outils_mission())]
    assert not PRIVES & grok.offerts[0]


# ── Ce qui sort d'une mission ────────────────────────────────────────────────────────────────────────────────────────
class Sorties:
    """Les canaux, remplacés au bord : ce que chacun a reçu."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, interface: bool, telephone: bool = True) -> None:
        self.ecran: list[str] = []
        self.telephone: list[str] = []
        self.bureau: list[str] = []

        def envoyer(titre: str, texte: str, **k: Any) -> tuple[bool, str]:
            self.telephone.append(f"{titre} {texte}")
            return True, ""

        def bureau(titre: str, texte: str) -> bool:
            self.bureau.append(f"{titre} {texte}")
            return True

        monkeypatch.setattr(ui_hook, "emit", (lambda m: self.ecran.append(str(m))) if interface else None)
        monkeypatch.setattr(ui_hook, "announce", None)
        monkeypatch.setattr(ntfy_tools, "disponible", lambda: telephone)
        monkeypatch.setattr(ntfy_tools, "envoyer", envoyer)
        monkeypatch.setattr(E, "notification_bureau", bureau)


def _rendre(expert: str, destination: str) -> str:
    """Une mission d'automatisation finie, par le vrai point d'entrée. → l'identifiant de l'automatisation."""
    a = Mo.Automatisation(
        id=Mo.nouvel_id(),
        declencheur="cron:0 7 * * 1",
        nom="le tri",
        action=Mo.Action(Mo.PHRASE, texte="trie", expert=expert),
        destination=destination,
    )
    Mo.sauver({a.id: a})
    m = _mission(
        expert, etat=missions.TERMINEE, resultat=f"{MARQUEUR} en tête.\nDétail.", origine=f"automatisation:{a.id}"
    )

    async def go() -> None:
        await missions.notifier(m)
        await asyncio.gather(*missions._fond)

    asyncio.run(go())
    return a.id


def _ecrit(dossier: Path) -> str:
    fichiers = [f for f in dossier.rglob("*") if f.is_file()]
    return "\n".join(f.read_text(encoding="utf-8") for f in fichiers)


def test_prive_a_l_ecran_seulement(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = Sorties(monkeypatch, interface=True)
    aid = _rendre("assistant", Mo.ECRAN)
    assert any(MARQUEUR in x for x in s.ecran)
    assert s.telephone == [] and s.bureau == []
    assert Mo.historique(aid)[0]["issue"] == Mo.TERMINEE
    ecrit = _ecrit(tmp_path)
    assert "essai" in _ecrit(tmp_path / "memoire")  # la mémoire sait que la mission a eu lieu
    assert (tmp_path / "evenements.jsonl").exists()
    assert MARQUEUR not in ecrit


@pytest.mark.parametrize("telephone", [True, False])
def test_prive_notifie_sans_contenu(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, telephone: bool) -> None:
    s = Sorties(monkeypatch, interface=False, telephone=telephone)
    _rendre("assistant", Mo.NOTIFICATION)
    recus = s.telephone if telephone else s.bureau
    assert len(recus) == 1 and "compte rendu prêt" in recus[0]
    assert MARQUEUR not in recus[0]
    assert MARQUEUR not in _ecrit(tmp_path)


def test_prive_hors_automatisation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = Sorties(monkeypatch, interface=False)
    m = _mission("assistant", etat=missions.TERMINEE, resultat=f"{MARQUEUR} en tête.")
    asyncio.run(missions.notifier(m))
    assert len(s.telephone) == 1 and MARQUEUR not in s.telephone[0]
    assert MARQUEUR not in _ecrit(tmp_path)


def test_une_mission_ordinaire_garde_ses_sorties(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = Sorties(monkeypatch, interface=False)
    aid = _rendre("veille", Mo.NOTIFICATION)
    assert MARQUEUR in s.telephone[0]
    assert MARQUEUR in _ecrit(tmp_path / "memoire")
    assert MARQUEUR in (tmp_path / "evenements.jsonl").read_text(encoding="utf-8")
    assert MARQUEUR in str(Mo.historique(aid)[0])


@pytest.mark.parametrize("action", ["resultat", "etat"])
def test_un_enfant_ne_voit_pas_une_mission_privee(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    s = Sorties(monkeypatch, interface=True)
    m = _mission("assistant", etat=missions.TERMINEE, resultat=f"{MARQUEUR} en tête.", etape=MARQUEUR)
    missions.sauver(m)
    monkeypatch.setattr(missions, "_G", None)

    def appeler(enfant: bool) -> str:
        monkeypatch.setattr(missions_tools, "_child", lambda: enfant)
        s.ecran.clear()

        async def go() -> Any:
            r = await missions_tools.mission.handler({"action": action, "mission": m.id})
            await asyncio.gather(*missions._fond)
            return r

        return str(asyncio.run(go())) + "".join(s.ecran)

    assert MARQUEUR in appeler(False)
    assert MARQUEUR not in appeler(True)


# ── L'agenda réel : un fichier iCal, avec un évènement répété ────────────────────────────────────────────────────────
def test_agenda_ical_avec_repetition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jour = date.today()
    ics = tmp_path / "a.ics"
    ics.write_text(
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//t//FR\r\nBEGIN:VEVENT\r\nUID:1\r\n"
        f"DTSTAMP:{jour:%Y%m%d}T000000Z\r\nDTSTART;VALUE=DATE:{jour:%Y%m%d}\r\nRRULE:FREQ=DAILY;COUNT=2\r\n"
        "SUMMARY:Dentiste\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("JARVIS_GCAL_ICS_URL", ics.as_uri())
    assert [e["quoi"] for e in agenda._events(jour, 1)] == ["Dentiste"]
    assert len(agenda._events(jour + timedelta(days=1), 1)) == 1
    assert agenda._events(jour + timedelta(days=2), 1) == []
