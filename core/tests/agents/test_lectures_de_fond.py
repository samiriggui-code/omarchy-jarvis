"""Les lectures « de fond » (priorité 1, phase 1) : ce qu'une mission peut lire sans ouvrir de fenêtre, sans rien envoyer
ni écrire. Les vrais gestionnaires des outils sont appelés ; seuls le réseau, le journal et l'interface sont remplacés."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from jarvis_core import osint
from jarvis_core.brain import missions
from jarvis_core.brain.omarchy_tools import tous
from jarvis_core.modules.communication.messages import mail_tools
from jarvis_core.modules.corps.soi import diagnostic
from jarvis_core.modules.monde.monde import actus_tools
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import garde
from jarvis_core.socle.util import ui_hook

LECTURES = ("mails_lire", "agenda_lire", "actus_lire", "monde_lire", "diagnostic_lire", "machine_lire")


def _outil(nom: str) -> Any:
    t = next((t for t in tous() if t.name == nom), None)
    assert t is not None, f"outil {nom} absent du catalogue"
    return t


def _appeler(nom: str, **args: Any) -> tuple[str, bool]:
    r = asyncio.run(_outil(nom).handler(args))
    return "".join(c["text"] for c in r["content"]), bool(r.get("is_error"))


@pytest.fixture(autouse=True)
def fenetres(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Tout ce qui partirait vers l'interface ou la voix ; aucun test ne doit rien y laisser."""
    vues: list[Any] = []
    monkeypatch.setattr(ui_hook, "emit", vues.append)
    monkeypatch.setattr(ui_hook, "show", lambda kind, **d: vues.append(kind))
    monkeypatch.setattr(ui_hook, "cue", lambda *a, **k: vues.append(a))
    yield vues
    assert vues == [], "une lecture de fond a ouvert une fenêtre ou parlé"


# ── Le registre : permis en mission, nulle part ailleurs ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("nom", LECTURES)
def test_permis_en_mission_seulement(nom: str) -> None:
    f = M.fiche(nom)
    assert f is not None and f.risque == M.LECTURE
    assert nom in missions.outils_mission("assistant")
    assert (nom in missions.outils_mission()) == (nom not in missions.RESERVES)  # mails et agenda : l'assistant seul
    for canal in M.CANAUX:
        assert M.decision(nom, contexte={"canal": canal}).permis == (canal == "mission"), canal


@pytest.mark.parametrize("nom", LECTURES)
def test_la_garde_refuse_hors_mission(nom: str) -> None:
    etat = garde.Etat()
    assert not garde.decider(nom, {}, garde.PLANIFIE, etat).refuse
    for origine in (garde.VOIX, garde.DISTANT, garde.IA):
        assert garde.decider(nom, {}, origine, etat).refuse, origine


def test_un_outil_sans_canaux_reste_permis_partout() -> None:
    assert M.decision("weather").permis
    assert M.decision("plex_search", contexte={"canal": "sessions"}).permis


def test_un_canal_inconnu_dans_un_manifeste_est_signale(monkeypatch: pytest.MonkeyPatch) -> None:
    def mal_ecrit(m: M.Module) -> M.Module:
        return replace(m, outils=tuple(replace(o, canaux=("misson",)) if o.nom in LECTURES else o for o in m.outils))

    monkeypatch.setattr(M, "_MODULES", tuple(mal_ecrit(m) for m in M._MODULES))
    assert any("misson" in e for e in M.verifier())


# ── Mails ────────────────────────────────────────────────────────────────────────────────────────────────────────────
class FauxImap:
    """Une boîte Gmail : note les commandes, et refuse tout ce qui modifierait la boîte."""

    commandes: list[tuple[Any, ...]] = []

    def __init__(self, *a: Any, **k: Any) -> None:
        pass

    def login(self, *a: Any) -> None:
        pass

    def logout(self) -> None:
        pass

    def select(self, boite: str, readonly: bool = False) -> None:
        assert readonly, "boîte ouverte en écriture"
        self.commandes.append(("select", boite))

    def uid(self, cmd: str, *args: Any) -> Any:
        self.commandes.append((cmd, *args))
        if cmd == "search":
            return "OK", [b"7 9"]
        assert cmd == "fetch" and "BODY.PEEK[" in args[1], "lecture qui marque le mail comme lu"
        if args[0] in ("404", b"404"):
            return "OK", [None]
        brut = (
            b"From: Ecole <ecole@example.org>\r\nTo: x@example.org\r\nSubject: Sortie\r\n"
            b"Date: Fri, 18 Dec 2026 10:00:00 +0100\r\n\r\nRendez-vous a 9 h."
        )
        return "OK", [(b"1 (FLAGS ())", brut)]


@pytest.fixture
def boite(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    monkeypatch.setenv("JARVIS_GMAIL_USER", "x@example.org")
    monkeypatch.setenv("JARVIS_GMAIL_APP_PASSWORD", "faux")
    monkeypatch.setattr(mail_tools, "_child", lambda: False)
    monkeypatch.setattr("imaplib.IMAP4_SSL", FauxImap)
    monkeypatch.setattr(FauxImap, "commandes", [])

    def interdit(*a: Any, **k: Any) -> None:
        raise AssertionError("un mail allait partir")

    monkeypatch.setattr("smtplib.SMTP_SSL", interdit)
    return FauxImap.commandes


def test_mails_le_schema_ne_sait_pas_envoyer() -> None:
    s = _outil("mails_lire").input_schema
    assert s["properties"]["action"]["enum"] == ["inbox", "search", "read"]
    assert not {"to", "subject", "body"} & set(s["properties"])
    assert s["additionalProperties"] is False


def test_mails_action_denvoi_refusee(boite: list[Any]) -> None:
    for action in ("send", "reply"):
        assert _appeler("mails_lire", action=action, to="a@b.c", body="x")[1]
    assert boite == []


@pytest.mark.parametrize(("action", "dossier"), [("inbox", "INBOX"), ("search", '"[Gmail]/All Mail"')])
def test_mails_lister_puis_lire_dans_la_meme_boite(boite: list[Any], action: str, dossier: str) -> None:
    """Un numéro de mail n'a de sens que dans sa boîte : ce que la recherche trouve se relit là où elle l'a trouvé."""
    texte, erreur = _appeler("mails_lire", action=action, query="from:ecole")
    assert not erreur
    lignes = json.loads(texte)
    assert lignes[0]["objet"] == "Sortie"
    boite.clear()
    texte, erreur = _appeler("mails_lire", action="read", uid=lignes[0]["uid"])
    assert not erreur
    assert json.loads(texte)["texte"] == "Rendez-vous a 9 h."
    assert boite[0] == ("select", dossier)


def test_mails_uid_invalide_ou_introuvable(boite: list[Any]) -> None:
    for uid in ("", "1:*", "inbox:1:*", "ailleurs:3"):
        assert _appeler("mails_lire", action="read", uid=uid)[1], uid
    assert boite == []
    texte, erreur = _appeler("mails_lire", action="read", uid="inbox:404")
    assert erreur and "introuvable" in texte


def test_mails_la_recherche_ne_sort_pas_de_ses_guillemets(boite: list[Any]) -> None:
    _appeler("mails_lire", action="search", query='facture" DELETED\r\nX')
    recherche = next(c for c in boite if c[0] == "search")[-1]
    assert recherche.count('"') == 2 and "\r" not in recherche and "\n" not in recherche


def test_mails_refuses_a_un_enfant(boite: list[Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mail_tools, "_child", lambda: True)
    assert _appeler("mails_lire", action="inbox")[1]
    assert boite == []


def test_mails_non_relies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mail_tools, "_child", lambda: False)
    monkeypatch.delenv("JARVIS_GMAIL_APP_PASSWORD", raising=False)
    assert _appeler("mails_lire", action="inbox")[1]


# ── Agenda ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_agenda(monkeypatch: pytest.MonkeyPatch) -> None:
    demandes: list[tuple[date, int]] = []

    def evenements(debut: date, jours: int) -> list[dict[str, Any]]:
        demandes.append((debut, jours))
        return [{"quand": "sam. 19/12", "quoi": "Dentiste"}] if len(demandes) == 1 else []

    monkeypatch.setenv("JARVIS_GCAL_ICS_URL", "https://example.org/a.ics")
    monkeypatch.setattr(mail_tools, "_events", evenements)
    texte, erreur = _appeler("agenda_lire")
    assert not erreur and json.loads(texte)[0]["quoi"] == "Dentiste"
    assert _appeler("agenda_lire", offset=3, days=400) == ("rien de prévu", False)
    assert demandes == [(date.today(), 1), (date.today() + timedelta(days=3), 31)]


def test_agenda_l_adresse_secrete_ne_sort_pas_dans_l_erreur(monkeypatch: pytest.MonkeyPatch) -> None:
    def en_panne(debut: date, jours: int) -> Any:
        raise OSError("https://example.org/private-SECRET/basic.ics injoignable")

    monkeypatch.setenv("JARVIS_GCAL_ICS_URL", "https://example.org/private-SECRET/basic.ics")
    monkeypatch.setattr(mail_tools, "_events", en_panne)
    texte, erreur = _appeler("agenda_lire")
    assert erreur and "SECRET" not in texte
    monkeypatch.delenv("JARVIS_GCAL_ICS_URL")
    assert _appeler("agenda_lire")[1]


# ── Actualités ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_actus_sans_reseaux_sociaux_ni_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def interdit() -> Any:
        raise AssertionError("les notifications personnelles ne se lisent pas en fond")

    monkeypatch.setattr(actus_tools, "_reseaux", interdit)
    monkeypatch.setattr(actus_tools, "CACHE", tmp_path / "actus.json")
    entree = {"title": "Un titre du jour", "link": "https://example.org/a", "yt_videoid": "abc"}
    monkeypatch.setattr(actus_tools, "_flux", lambda url: [entree])
    monkeypatch.setattr(actus_tools, "_hn", lambda: [{"titre": "Un outil", "source": "Hacker News", "lien": ""}])
    monkeypatch.setattr(actus_tools, "_depots", lambda: ([], []))
    texte, erreur = _appeler("actus_lire")
    assert not erreur and "Un titre du jour" in texte
    assert "à l'écran" not in texte
    assert "Un outil" in _appeler("actus_lire", partie="tech")[0]
    assert not (tmp_path / "actus.json").exists()


# ── Monde ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_monde_compact_et_sans_coordonnees(monkeypatch: pytest.MonkeyPatch) -> None:
    base = {"maj": "2026-12-19T10:00:00+00:00", "perime": False, "erreur": None, "total": 1}
    seisme = {"magnitude": 6.1, "lieu": "Chili", "heure": base["maj"], "lat": -30.0, "lon": -71.0, "url": "u", "id": "i"}
    feu = {
        "lat": 45.1234,
        "lon": 4.5678,
        "date": "2026-12-19",
        "heure_utc": "02:00",
        "confiance": "haute",
        "puissance_mw": 3.0,
        "distance_km": 12,
    }
    monkeypatch.setattr(osint, "seismes", lambda **k: {**base, "source": "USGS", "elements": [seisme]})
    monkeypatch.setattr(osint, "catastrophes", lambda **k: {**base, "source": "GDACS", "elements": [], "maj": None})
    monkeypatch.setattr(osint, "incendies", lambda **k: {**base, "source": "FIRMS", "elements": [feu]})
    monkeypatch.setattr(osint.lieux, "maison", lambda: {"lat": 45.0, "lon": 4.5, "nom": "la maison"})
    texte, erreur = _appeler("monde_lire")
    d = json.loads(texte)
    assert not erreur
    assert d["seismes"]["elements"][0]["lieu"] == "Chili"
    assert d["catastrophes"]["maj"] is None
    assert d["feux_pres_de_la_maison"]["elements"][0]["distance_km"] == 12
    assert '"lat"' not in texte and '"lon"' not in texte
    monkeypatch.setenv("JARVIS_MONDE", "0")
    assert _appeler("monde_lire")[1]


# ── Diagnostic ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_diagnostic_sans_historique_ni_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    demandes: list[tuple[float, list[str]]] = []

    def journal(heures: float, unites: Any) -> list[dict[str, Any]]:
        demandes.append((heures, list(unites)))
        return [{"t": time.time(), "msg": "AgentBrain échec : « phrase privée »", "service": "jarvis-core"}]

    def interdit(res: Any) -> str:
        raise AssertionError("une lecture de fond n'écrit pas de note")

    monkeypatch.setattr(diagnostic, "_journal", journal)
    monkeypatch.setattr(diagnostic, "_note", interdit)
    monkeypatch.setattr(diagnostic, "HISTORIQUE", tmp_path / "historique.json")
    texte, erreur = _appeler("diagnostic_lire", heures=1000)
    assert not erreur and "cerveau" in texte and "phrase privée" not in texte
    assert demandes == [(72.0, [f"{s}.service" for s in diagnostic.services()])]
    assert not (tmp_path / "historique.json").exists()


# ── Machine ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from types import SimpleNamespace as N

    import psutil

    def interdit(*a: Any, **k: Any) -> None:
        raise AssertionError("aucune commande")

    monkeypatch.setattr(subprocess, "Popen", interdit)
    capteurs = {"coretemp": [N(current=79.0), N(current=81.0)], "nvme": [N(current=31.0)], "vide": []}
    monkeypatch.setattr(psutil, "sensors_temperatures", lambda: capteurs)
    texte, erreur = _appeler("machine_lire")
    d = json.loads(texte)
    assert not erreur
    assert "CPU" in d["etat"] and "RAM" in d["etat"] and "disque" in d["etat"]
    assert d["temperatures_c"] == {"coretemp": 81, "nvme": 31}
    assert 1 <= len(d["programmes"]) <= 5
    assert set(d["programmes"][0]) == {"nom", "cpu_pct", "memoire_mo"}
    assert _outil("machine_lire").input_schema["properties"] == {}
