"""La boucle vocale (chantier « Jarvis structuré », étape 9) : `jarvis_core/boucle/` et la voix Pipecat.

- le moteur se choisit par le réglage déclaré `voix.moteur` (JARVIS_VOIX) ; défaut et valeur inconnue : classique ;
- la boucle classique est rangée sous boucle/ (mêmes modules, mêmes noms de journaux) et l'agent du bureau la trouve ;
- la prise de jarvis-core (vrai socket Unix, cerveau simulé) : chaque phrase entre par la chaîne des canaux avec
  l'origine VOIX, la réponse repart phrase par phrase, une coupure annule le tour et le moteur, un écho est refusé ;
- le tour du cerveau du bureau en texte (orchestrateur simulé) : parole anticipée, rien de synthétisé par le Core ;
- les cas qui demandent Pipecat (chaîne construite avec des services simulés, banc) tournent dans l'environnement de
  la voix quand il existe (tests/boucle/voix_pipecat_cas.py).
Aucun micro, aucune enceinte, aucun service extérieur.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

CORE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CORE))

from jarvis_core import boucle  # noqa: E402
from jarvis_core.boucle.pipecat import prise, protocole  # noqa: E402
from jarvis_core.modules.famille.personas import personas  # noqa: E402
from jarvis_core.socle.config import config as C  # noqa: E402
from jarvis_core.socle.securite import critique, garde, owner_gate  # noqa: E402
from jarvis_core.voice import speaker_id  # noqa: E402

JARVIS = {"qui": "jarvis", "voix": "", "langue": "fr"}  # la voix habituelle


@pytest.fixture(autouse=True)
def _propre(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    monkeypatch.setenv("JARVIS_VOIX_LOG_PATH", str(tmp_path / "voix.jsonl"))
    monkeypatch.setitem(personas._state, "persona", None)  # pas le personnage en cours dans le vrai Jarvis
    critique.reset()
    owner_gate.reset()
    garde.reset()
    yield
    critique.reset()
    owner_gate.reset()
    garde.reset()
    speaker_id.set_last(speaker_id.INACTIVE)


# ── le choix du moteur ───────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("valeur", "attendu"),
    [
        (None, "classique"),
        ("", "classique"),
        ("classique", "classique"),
        ("pipecat", "pipecat"),
        (" PipeCat ", "pipecat"),
        ("octop", "classique"),
    ],
)
def test_moteur_choisi_par_le_reglage(valeur: str | None, attendu: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if valeur is None:
        monkeypatch.delenv("JARVIS_VOIX", raising=False)
    else:
        monkeypatch.setenv("JARVIS_VOIX", valeur)
    assert boucle.moteur() == attendu


def test_reglage_declare_au_schema() -> None:
    r = C.reglage("JARVIS_VOIX")
    assert r is not None and r.id == "voix.moteur" and r.type == C.CHOIX
    assert r.defaut == boucle.CLASSIQUE and set(r.choix) == set(boucle.MOTEURS) and r.redemarrage


def test_la_boucle_classique_est_rangee_sous_boucle() -> None:
    from jarvis_core.boucle import coupure, ecoute, fin_de_parole, journal_voix, transcription
    from jarvis_core.desktop import agent

    assert agent.ecoute is ecoute and agent.endpoint is fin_de_parole and agent.voixlog is journal_voix
    assert agent.BargeDetector is coupure.BargeDetector
    assert (
        coupure.logger.name == "jarvis.desktop.barge" and transcription.logger.name == "jarvis.desktop.stt"
    )  # journaux inchangés
    assert agent.DesktopAgent._voix_pipecat is None  # classique : aucune prise


def test_l_orbe_passe_par_la_voix_pipecat_quand_elle_est_branchee() -> None:
    from jarvis_core.desktop.agent import DesktopAgent

    vus: list[str] = []

    class Prise:
        async def commande_orbe(self, c: str) -> bool:
            vus.append(c)
            return c == "listen"

    agent = object.__new__(DesktopAgent)
    agent._voix_pipecat = Prise()

    async def activer(_d: str) -> None:
        vus.append("micro du Core")

    agent.__dict__["_activer"] = activer
    asyncio.run(agent.on_command("listen"))
    assert vus == ["listen"]  # le micro du Core n'est pas ouvert : c'est la voix Pipecat qui écoute


def test_un_clic_sur_l_orbe_pendant_qu_il_reflechit_n_annule_pas_la_reponse(tmp_path: Path) -> None:
    async def jouer() -> tuple[bool, bool, bool]:
        p = prise.PriseVoix(lambda *_: asyncio.sleep(0), interrompre=None, chemin=tmp_path / "p.sock")
        p._tour = asyncio.ensure_future(asyncio.sleep(30))
        p.etat_voix = "thinking"
        pris = await p.commande_orbe("orb")
        continue_ = p._tour is not None and not p._tour.done()
        p.etat_voix = "speaking"  # quand il parle, le clic le fait toujours taire
        await p.commande_orbe("orb")
        return pris, continue_, p._tour is None

    assert asyncio.run(jouer()) == (True, True, True)


# ── la prise de jarvis-core ──────────────────────────────────────────────────────────────────────────────────────────
class Ecran:
    def __init__(self) -> None:
        self.etats: list[str] = []
        self.textes: list[tuple[str, str]] = []
        self.niveaux: list[float] = []
        self.cible = "tablette"

    def state(self, e: str) -> None:
        self.etats.append(e)

    def level(self, v: float) -> None:
        self.niveaux.append(v)

    def emit(self, m: dict[str, Any]) -> None:
        if m.get("t") == "text":
            self.textes.append((m["role"], m["text"]))


class Voix:
    """Le service de la voix vu de la prise : un client du socket."""

    def __init__(self, chemin: Path) -> None:
        self.chemin = chemin

    async def __aenter__(self) -> Voix:
        self.lecteur, self.ecrivain = await asyncio.open_unix_connection(str(self.chemin))
        return self

    async def __aexit__(self, *_: Any) -> None:
        self.ecrivain.close()

    async def envoyer(self, paquet: dict[str, Any]) -> None:
        self.ecrivain.write(protocole.encoder(paquet))
        await self.ecrivain.drain()

    async def recevoir(self) -> dict[str, Any]:
        paquet = protocole.decoder(await asyncio.wait_for(self.lecteur.readline(), 3))
        assert paquet is not None
        return paquet

    async def jusqua_fin(self) -> list[dict[str, Any]]:
        recus = [await self.recevoir()]
        while recus[-1]["type"] not in ("fin", "erreur", "refus"):
            recus.append(await self.recevoir())
        return recus


def _avec_prise(tmp_path: Path, cerveau: prise.Cerveau, scenario: Any, **kw: Any) -> Any:
    async def tout() -> Any:
        p = prise.PriseVoix(cerveau, chemin=tmp_path / f"p-{time.time_ns()}.sock", **kw)
        await p.demarrer()
        try:
            assert os.stat(p.chemin).st_mode & 0o777 == 0o600
            async with Voix(p.chemin) as v:
                return await scenario(p, v)
        finally:
            await p.arreter()

    return asyncio.run(tout())


def test_une_phrase_entre_avec_l_origine_voix_et_la_reponse_repart_phrase_par_phrase(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis_core.socle.securite import project_policy

    entendu: list[tuple[str, bool]] = []
    monkeypatch.setattr(project_policy, "heard", lambda t, trusted=True: entendu.append((t, trusted)))
    garde.fixer_origine(garde.DISTANT, "Telegram")  # le tour d'avant venait de loin
    recues: list[tuple[str, tuple[str, str]]] = []

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        recues.append((texte, garde.origine_courante()))
        await dire("Il est midi.")
        await dire("Autre chose, monsieur ?")

    ecran = Ecran()

    async def scenario(p: prise.PriseVoix, v: Voix) -> list[dict[str, Any]]:
        await v.envoyer({"type": "etat", "etat": "listening"})
        await v.envoyer({"type": "niveau", "v": 3})
        await v.envoyer({"type": "phrase", "texte": " Quelle heure est-il ? ", "id": 7})
        return await v.jusqua_fin()

    recus = _avec_prise(tmp_path, cerveau, scenario, ecran=ecran)
    assert recues == [("Quelle heure est-il ?", (garde.VOIX, "voix"))]  # chaîne des canaux : VOIX, sur place
    assert critique.distant() is None  # la voix ne signale aucune distance
    assert entendu == [("Quelle heure est-il ?", True)]  # accord parlé possible (fonction « qui parle » coupée)
    assert [(r["type"], r.get("texte"), r["id"]) for r in recus] == [
        ("mot", "Il est midi.", 7),
        ("mot", "Autre chose, monsieur ?", 7),
        ("fin", None, 7),
    ]
    assert ecran.etats == ["listening", "thinking"] and ecran.niveaux == [1.0] and ecran.cible == ""
    assert ecran.textes == [("user", "Quelle heure est-il ?"), ("jarvis", "Il est midi. Autre chose, monsieur ?")]


def test_la_coupure_annule_le_tour_et_le_moteur(tmp_path: Path) -> None:
    etapes: list[str] = []

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        await dire("Il était une fois…")
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            etapes.append("tour annulé")
            raise

    async def interrompre() -> None:
        etapes.append("moteur interrompu")

    async def scenario(p: prise.PriseVoix, v: Voix) -> dict[str, Any]:
        await v.envoyer({"type": "phrase", "texte": "Raconte une histoire", "id": 1})
        premier = await v.recevoir()
        await v.envoyer({"type": "annuler"})
        for _ in range(50):
            if len(etapes) == 2:
                break
            await asyncio.sleep(0.02)
        return premier

    premier = _avec_prise(tmp_path, cerveau, scenario, interrompre=interrompre)
    assert premier["type"] == "mot" and etapes == ["tour annulé", "moteur interrompu"]


def test_un_echo_de_sa_voix_est_refuse_sans_cerveau(tmp_path: Path) -> None:
    appels: list[str] = []

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        appels.append(texte)

    async def scenario(p: prise.PriseVoix, v: Voix) -> list[dict[str, Any]]:
        loc = protocole.locuteur_en_paquet(speaker_id.Verdict("jarvis", "Jarvis", 0.92))
        await v.envoyer({"type": "phrase", "texte": "Il est midi.", "id": 3, "locuteur": loc})
        return await v.jusqua_fin()

    recus = _avec_prise(tmp_path, cerveau, scenario)
    assert recus == [{"type": "refus", "id": 3}] and appels == []


def test_une_voix_d_enfant_ne_vaut_pas_accord(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.securite import project_policy

    entendu: list[bool] = []
    monkeypatch.setattr(project_policy, "heard", lambda t, trusted=True: entendu.append(trusted))
    monkeypatch.setenv("JARVIS_SPEAKER_ID", "1")

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        await dire("D'accord.")

    async def scenario(p: prise.PriseVoix, v: Voix) -> list[dict[str, Any]]:
        loc = protocole.locuteur_en_paquet(speaker_id.Verdict("connu", "Enfant", 0.8, adult=False))
        await v.envoyer({"type": "phrase", "texte": "oui", "id": 4, "locuteur": loc})
        return await v.jusqua_fin()

    recus = _avec_prise(tmp_path, cerveau, scenario)
    assert recus[-1]["type"] == "fin" and entendu == [False]
    assert speaker_id.last().status == "connu" and not speaker_id.last().sensitive_ok  # les gardes suivent CETTE voix


def test_une_panne_du_cerveau_rend_erreur(tmp_path: Path) -> None:
    async def cerveau(texte: str, dire: prise.Dire) -> None:
        raise RuntimeError("panne simulée")

    async def scenario(p: prise.PriseVoix, v: Voix) -> list[dict[str, Any]]:
        await v.envoyer({"type": "phrase", "texte": "bonjour", "id": 5})
        await v.envoyer({"type": "phrase", "texte": "   ", "id": 6})  # vide : ignorée
        return await v.jusqua_fin()

    assert _avec_prise(tmp_path, cerveau, scenario) == [{"type": "erreur", "id": 5}]


def test_l_orbe_commande_la_voix(tmp_path: Path) -> None:
    async def cerveau(texte: str, dire: prise.Dire) -> None:
        return None

    async def scenario(p: prise.PriseVoix, v: Voix) -> tuple[bool, bool, bool, list[dict[str, Any]]]:
        for _ in range(50):
            if p.connectee:
                break
            await asyncio.sleep(0.01)
        a = await p.commande_orbe("listen")
        b = await p.commande_orbe("stop")
        c = await p.commande_orbe("say bonjour")
        await p.annoncer("Rappel : la réunion commence.")
        return a, b, c, [await v.recevoir() for _ in range(3)]

    a, b, c, recus = _avec_prise(tmp_path, cerveau, scenario)
    assert (a, b, c) == (True, False, False)  # « stop » continue aussi par le chemin habituel du bureau
    assert recus == [
        {"type": "ecouter"},
        {"type": "stop"},
        {"type": "annonce", "texte": "Rappel : la réunion commence.", "timbre": JARVIS},
    ]


# ── le tour du cerveau du bureau, en texte ───────────────────────────────────────────────────────────────────────────
def test_le_cerveau_du_bureau_repond_en_texte_phrase_par_phrase(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.boucle import parole_anticipee as phrases
    from jarvis_core.desktop import fastpath

    async def pas_de_raccourci(_t: str) -> None:
        return None

    monkeypatch.setattr(fastpath, "try_fast", pas_de_raccourci)

    class Orch:
        _texte_seul = False  # l'état du téléphone : jamais touché par la voix Pipecat

        async def handle_user_chat(self, ws: Any, texte: str) -> None:
            assert ws.texte_seul and not self._texte_seul  # le Core ne synthétise rien, par l'état de la connexion
            p = phrases.courante
            assert p is not None
            for morceau in ("Bonjour. ", "Il fait beau. ", "À bientôt."):
                p.texte("b", morceau)
            p.fin_bloc("b")
            await ws.send('{"type": "chat_reply", "text": "Bonjour. Il fait beau. À bientôt."}')
            await ws.send('{"type": "tts_skipped", "reason": "telephone", "text": "Bonjour. Il fait beau. À bientôt."}')

    orch, dites = Orch(), []

    async def dire(p: str) -> None:
        dites.append(p)

    asyncio.run(prise.cerveau_du_bureau(orch)("Quel temps fait-il ?", dire))
    assert dites == ["Bonjour.", "Il fait beau.", "À bientôt."] and orch._texte_seul is False
    assert phrases.courante is None


def test_le_cerveau_du_bureau_garde_les_commandes_instantanees(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.desktop import fastpath

    async def raccourci(t: str) -> str:
        return "§mission_dev_music_stop" if "musique" in t else "Volume à 30."

    monkeypatch.setattr(fastpath, "try_fast", raccourci)

    class Orch:
        async def handle_user_chat(self, ws: Any, texte: str) -> None:
            raise AssertionError("un ordre simple ne va pas au cerveau")

    dites: list[str] = []

    async def dire(p: str) -> None:
        dites.append(p)

    tour = prise.cerveau_du_bureau(Orch())
    asyncio.run(tour("coupe la musique", dire))
    asyncio.run(tour("volume à 30", dire))
    assert dites == ["Je coupe la musique.", "Volume à 30."]


# ── la voix Pipecat dans l'agent du bureau : annonces, occupation, qui parle, téléphone ─────────────────────────────
def _agent_pipecat(prise_voix: Any) -> Any:
    """Un agent du bureau sans démarrage (ni micro, ni orbe, ni cerveau) : seulement ce que lisent les annonces."""
    from jarvis_core.boucle import ecoute
    from jarvis_core.desktop.agent import DesktopAgent

    agent: Any = object.__new__(DesktopAgent)
    agent._voix_pipecat = prise_voix
    agent._etat = ecoute.Etat()
    agent._turn_t0, agent._player, agent._dictate_next = 0.0, None, False
    agent._speech_gen, agent._play_lock, agent._recent_said = 0, asyncio.Lock(), []
    agent.notes = []

    class Pont:
        cible = "tablette"

        def emit(self, m: dict[str, Any]) -> None:
            agent.notes.append(("ecran", m.get("text")))

    async def notifier(texte: str) -> None:
        agent.notes.append(("notification", texte))

    async def synthese(_t: str) -> dict[str, Any]:
        raise AssertionError("en mode pipecat, le Core ne synthétise pas l'annonce")

    agent.bridge = Pont()
    agent.__dict__["_notify"] = notifier
    agent.orch = type("Orch", (), {"speak": staticmethod(synthese)})()
    return agent


def _sans_ne_pas_deranger(monkeypatch: pytest.MonkeyPatch) -> None:
    """L'annonce demande au shell d'Omarchy s'il est en « ne pas déranger » : réponse simulée « off »."""

    class Proc:
        async def communicate(self) -> tuple[bytes, bytes]:
            return b"off\n", b""

    async def faux_exec(*_a: Any, **_k: Any) -> Proc:
        return Proc()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", faux_exec)


def test_une_annonce_part_vers_la_voix_pipecat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _sans_ne_pas_deranger(monkeypatch)

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        return None

    async def scenario(p: prise.PriseVoix, v: Voix) -> tuple[dict[str, Any], list[Any]]:
        for _ in range(50):
            if p.connectee:
                break
            await asyncio.sleep(0.01)
        agent = _agent_pipecat(p)
        annonce = asyncio.ensure_future(agent.announce("Le linge est prêt."))
        recu = await v.recevoir()
        await v.envoyer({"type": "etat", "etat": "speaking"})
        await asyncio.sleep(0.1)
        assert not annonce.done()                 # la file attend la fin du son
        await v.envoyer({"type": "etat", "etat": "idle"})
        await asyncio.wait_for(annonce, 3)
        return recu, agent.notes

    recu, notes = _avec_prise(tmp_path, cerveau, scenario)
    assert recu == {"type": "annonce", "texte": "Le linge est prêt.", "timbre": JARVIS}
    assert notes == [("ecran", "Le linge est prêt.")]  # affichée, dite par la voix à part, sans notification


def test_une_annonce_sans_voix_connectee_devient_une_notification(monkeypatch: pytest.MonkeyPatch) -> None:
    _sans_ne_pas_deranger(monkeypatch)

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        return None

    agent = _agent_pipecat(prise.PriseVoix(cerveau, interrompre=None))  # jamais démarrée : aucune voix connectée
    asyncio.run(agent.announce("Le linge est prêt."))
    assert agent.notes[-1] == ("notification", "Le linge est prêt.")


def test_busy_voit_les_tours_et_les_etats_de_la_voix_pipecat(tmp_path: Path) -> None:
    libre = asyncio.Event()

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        await libre.wait()

    async def attendre(cond: Any) -> bool:
        for _ in range(100):
            if cond():
                return True
            await asyncio.sleep(0.01)
        return False

    async def scenario(p: prise.PriseVoix, v: Voix) -> list[bool]:
        agent = _agent_pipecat(p)
        await attendre(lambda: p.connectee)
        vus = [agent._busy()]  # voix au repos
        await v.envoyer({"type": "etat", "etat": "speaking"})
        vus.append(await attendre(agent._busy))  # elle parle (une annonce, la fin d'une réponse)
        await v.envoyer({"type": "etat", "etat": "idle"})
        vus.append(await attendre(lambda: not agent._busy()))  # de nouveau au repos
        await v.envoyer({"type": "phrase", "texte": "Raconte une histoire", "id": 1})
        vus.append(await attendre(agent._busy))  # un tour du cerveau en cours, même voix « idle »
        libre.set()
        await v.jusqua_fin()
        vus.append(await attendre(lambda: not agent._busy()))  # tour fini, voix au repos
        return vus

    vus = _avec_prise(tmp_path, cerveau, scenario, interrompre=None, entrer=lambda t, loc: True)
    assert vus == [False, True, True, True, True]


def test_le_telephone_attend_un_tour_de_la_voix_pipecat(tmp_path: Path) -> None:
    libre = asyncio.Event()

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        await libre.wait()

    async def scenario(p: prise.PriseVoix, v: Voix) -> str:
        agent = _agent_pipecat(p)
        agent._telephone = None
        await v.envoyer({"type": "phrase", "texte": "Raconte une histoire", "id": 1})
        for _ in range(100):
            if p.occupee:
                break
            await asyncio.sleep(0.01)
        reponse = await agent.tour_telephone("ça va ?")
        libre.set()
        await v.jusqua_fin()
        return reponse

    reponse = _avec_prise(tmp_path, cerveau, scenario, interrompre=None, entrer=lambda t, loc: True)
    assert reponse.startswith("Je suis occupé à la maison")


def test_qui_parle_accompagne_la_phrase_comme_dans_la_voix_classique(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le verdict venu de la voix Pipecat (locuteur.py) passe par la même indication que la voix classique
    (DesktopAgent._declare_speaker), placée devant la phrase au même format (« <indication> <phrase> »)."""
    from jarvis_core.desktop import fastpath
    from jarvis_core.socle.securite import project_policy

    async def pas_de_raccourci(_t: str) -> None:
        return None

    monkeypatch.setattr(fastpath, "try_fast", pas_de_raccourci)
    monkeypatch.setattr(project_policy, "heard", lambda t, trusted=True: None)
    monkeypatch.setenv("JARVIS_SPEAKER_ID", "1")
    recues: list[str] = []

    class Orch:
        async def handle_user_chat(self, ws: Any, texte: str) -> None:
            recues.append(texte)
            await ws.send('{"type": "tts_skipped", "reason": "voix_pipecat", "text": "Bien."}')

    agent = _agent_pipecat(None)
    verdicts = [
        speaker_id.Verdict("connu", "Invité-essai", 0.81, adult=True),  # inconnu du foyer : personas inchangé
        speaker_id.Verdict("ambigu", "", 0.4),
    ]

    async def scenario(p: prise.PriseVoix, v: Voix) -> None:
        for i, verdict in enumerate(verdicts):
            loc = protocole.locuteur_en_paquet(verdict)
            await v.envoyer({"type": "phrase", "texte": "Quelle heure est-il ?", "id": i, "locuteur": loc})
            await v.jusqua_fin()

    cerveau = prise.cerveau_du_bureau(Orch(), agent._declare_speaker)
    _avec_prise(tmp_path, cerveau, scenario, interrompre=None)
    attendues = [
        f"{agent._declare_speaker(speaker_id.Verdict(**protocole.locuteur_en_paquet(v)))} Quelle heure est-il ?"
        for v in verdicts
    ]
    assert recues == attendues
    assert recues[0].startswith("[Voix reconnue : Invité-essai") and recues[1].startswith("[Voix non identifiée")


def test_sans_qui_parle_la_phrase_part_telle_quelle(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.desktop import fastpath

    async def pas_de_raccourci(_t: str) -> None:
        return None

    monkeypatch.setattr(fastpath, "try_fast", pas_de_raccourci)
    monkeypatch.delenv("JARVIS_SPEAKER_ID", raising=False)
    recues: list[str] = []

    class Orch:
        async def handle_user_chat(self, ws: Any, texte: str) -> None:
            recues.append(texte)

    async def dire(_p: str) -> None:
        return None

    agent = _agent_pipecat(None)
    asyncio.run(prise.cerveau_du_bureau(Orch(), agent._declare_speaker)("Bonjour", dire))
    assert recues == ["Bonjour"]  # fonction « qui parle » coupée : aucune indication, comme la voix classique


def test_le_chat_repond_en_texte_a_la_connexion_de_la_voix_pipecat() -> None:
    """Le message de chat lit `texte_seul` sur la connexion (voix Pipecat) ou sur l'orchestrateur (téléphone)."""
    import inspect

    from jarvis_core.surfaces.ws.handlers import chat

    source = inspect.getsource(chat.ChatHandlerMixin)
    assert source.count('getattr(ws, "texte_seul", False)') == 2  # le refus de la garde et la réponse
    assert prise._Capture.texte_seul is True


# ── le protocole ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_protocole() -> None:
    assert protocole.decoder(protocole.encoder({"type": "mot", "texte": "é"})) == {"type": "mot", "texte": "é"}
    assert (
        protocole.decoder(b"") is None and protocole.decoder(b"[1]") is None and protocole.decoder(b'{"a": 1}') is None
    )
    assert protocole.locuteur_du_paquet({"status": "connu", "name": "x", "score": "0.5", "embedding": [1]}) == {
        "status": "connu",
        "name": "x",
        "score": 0.5,
        "owner": False,
        "adult": False,
    }
    assert protocole.locuteur_du_paquet({"name": "x"}) is None and protocole.locuteur_du_paquet("connu") is None
    assert protocole.chemin_prise().parent == protocole.chemin_commandes().parent


# ── les cas qui demandent Pipecat, dans l'environnement de la voix ───────────────────────────────────────────────────
@pytest.mark.lent
def test_cas_pipecat_dans_l_environnement_de_la_voix() -> None:
    python = protocole.environnement_voix() / "bin" / "python"
    if not python.is_file():
        pytest.skip(f"environnement de la voix absent ({python}) : voir core/requirements-voix.txt")
    r = subprocess.run(
        [
            str(python),
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-W",
            "ignore::DeprecationWarning",
            "tests/boucle/voix_pipecat_cas.py",
        ],
        cwd=CORE,
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]


def test_la_voix_pipecat_juge_avec_le_moteur_des_profils(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Le 20/12 : locuteur.charger() imposait SpeechBrain, absent de l'environnement de la voix, alors que les profils
    du foyer sont enrôlés en ONNX : personne n'était jamais reconnu. Il prend maintenant le moteur du réglage
    JARVIS_SPEAKER_BACKEND (défaut « auto »), comme la boucle classique."""
    import numpy as np

    from jarvis_core.boucle.pipecat import locuteur

    class _Onnx:
        name = "onnx:speaker"

        def __call__(self, x: Any) -> Any:
            return np.ones(4, dtype=np.float32)

    demandes: list[str | None] = []

    def moteur(backend: str | None = None) -> Any:
        demandes.append(backend)
        return _Onnx() if backend in (None, "auto", "onnx") else None  # SpeechBrain absent, comme sur la machine

    monkeypatch.setenv("JARVIS_SPEAKER_ID", "1")
    monkeypatch.setenv("JARVIS_SPEAKER_DIR", str(tmp_path))
    monkeypatch.setattr(speaker_id, "load_embedder", moteur)
    speaker_id.ProfileStore().save(speaker_id.Profile("proprio", "Proprio", np.ones(4), owner=True, backend="onnx:speaker"))
    ident = locuteur.charger()
    assert ident is not None and ident.active, demandes
    son = (np.sin(np.arange(16000) / 5) * 8000).astype(np.int16).tobytes()
    assert locuteur.juger(ident, son).status == "connu"


# ── une seule bouche (22/12) : ce que le Core dit passe par la voix à part, et chacun attend son tour ────────────────
class _FausseVoix:
    """La prise vue par l'agent : note ce qu'on lui confie, sans son."""

    connectee = True

    def __init__(self, etat: str = "idle", entier: bool = True) -> None:
        self.dit: list[Any] = []
        self.etat_voix, self.entier, self.tu = etat, entier, 0

    @property
    def occupee(self) -> bool:
        return self.etat_voix in ("listening", "thinking", "speaking")

    async def dire_jusqu_au_bout(self, texte: str) -> bool:
        assert self.etat_voix not in ("thinking", "speaking"), "deux voix en même temps"
        self.etat_voix = "speaking"
        await asyncio.sleep(0.15)
        self.etat_voix = "idle"
        self.dit.append(texte)
        return self.entier

    async def se_taire(self) -> None:
        self.tu += 1


def _agent_qui_parle(monkeypatch: pytest.MonkeyPatch, voix: _FausseVoix) -> Any:
    from jarvis_core.desktop.agent import DesktopAgent

    a: Any = object.__new__(DesktopAgent)
    a._voix_pipecat, a._player, a._speech_gen, a._play_lock = voix, None, 0, asyncio.Lock()
    a._recent_said, a._dictate_next, a._turn, a._origine, a._turn_t0 = [], False, None, "clavier", 0.0
    a._narrating, a._speaking_text, a._tour_interne = False, "", False
    a.bridge = type("B", (), {"state": lambda *_: None, "level": lambda *_: None})()
    monkeypatch.setattr(a, "_ecoute", lambda ev: None, raising=False)
    monkeypatch.setattr(a, "_arm_nudge", lambda: None, raising=False)
    monkeypatch.setattr(a, "_arm_tour", lambda: None, raising=False)

    async def interdit(*_: Any) -> bool:
        raise AssertionError("le lecteur du Core ne doit plus parler quand la voix à part est là")

    monkeypatch.setattr(a, "_jouer_flux", interdit, raising=False)
    monkeypatch.setattr(a, "_jouer_wav", interdit, raising=False)
    return a


def test_deux_reponses_du_core_se_suivent_par_la_voix_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scene() -> list[str]:
        v = _FausseVoix()
        a = _agent_qui_parle(monkeypatch, v)
        await asyncio.gather(a._play({"text": "Un.", "flux": {"texte": "Un.", "voix": "x"}}), a._play({"text": "Deux.", "audio_b64": "AAAA"}))
        return v.dit

    assert asyncio.run(scene()) == ["Un.", "Deux."]


def test_une_reponse_tapee_attend_la_fin_de_la_phrase_et_un_brief_la_fin_de_la_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scene(interne: bool) -> tuple[list[str], list[str]]:
        v = _FausseVoix("speaking")
        a = _agent_qui_parle(monkeypatch, v)
        a._tour_interne = interne
        t = asyncio.ensure_future(a._play({"text": "Bonsoir.", "flux": {"texte": "Bonsoir.", "voix": "x"}}))
        await asyncio.sleep(0.3)
        assert v.dit == []
        v.etat_voix = "listening"                 # il a fini sa phrase, la conversation continue
        await asyncio.sleep(0.5)
        pendant = list(v.dit)
        v.etat_voix = "idle"
        await t
        return pendant, v.dit

    assert asyncio.run(scene(False)) == (["Bonsoir."], ["Bonsoir."])
    assert asyncio.run(scene(True)) == ([], ["Bonsoir."])


def test_stop_fait_taire_la_voix_a_part(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scene() -> int:
        v = _FausseVoix()
        a = _agent_qui_parle(monkeypatch, v)
        t = asyncio.ensure_future(a._play({"text": "Longue phrase.", "audio_b64": "AAAA"}))
        await asyncio.sleep(0.05)
        await a.stop_speaking()
        await t
        return v.tu

    assert asyncio.run(scene()) == 1


def test_la_prise_sait_si_la_phrase_a_ete_coupee(tmp_path: Path) -> None:
    async def scene(coupe: bool) -> bool:
        p = prise.PriseVoix(lambda *_: None, chemin=tmp_path / f"{coupe}.sock")  # type: ignore[arg-type]
        await p.demarrer()
        lecteur, ecrivain = await asyncio.open_unix_connection(str(p.chemin))
        await asyncio.sleep(0.05)
        t = asyncio.ensure_future(p.dire_jusqu_au_bout("Bonjour."))
        await lecteur.readline()
        ecrivain.write(protocole.encoder({"type": "etat", "etat": "speaking"}))
        await asyncio.sleep(0.15)
        ecrivain.write(protocole.encoder({"type": "etat", "etat": "listening"} | ({"coupe": True} if coupe else {})))
        r = await asyncio.wait_for(t, 3)
        ecrivain.close()
        await p.arreter()
        return r

    assert asyncio.run(scene(False)) is True and asyncio.run(scene(True)) is False


def test_deux_tours_croises_ne_melangent_pas_leur_texte() -> None:
    from jarvis_core.boucle import parole_anticipee as phrases

    async def dire(_: str) -> None:
        return None

    async def tour(p: Any) -> Any:
        phrases.poser(p)
        await asyncio.sleep(0.02)
        lu = phrases.du_tour()
        phrases.retirer(p)
        return lu

    async def scene() -> None:
        voix = phrases.ParoleAnticipee(dire)
        assert await asyncio.gather(tour(voix), tour(None)) == [voix, None]
        assert phrases.courante is None

    asyncio.run(scene())


def test_une_annonce_attend_son_tour_et_ne_se_repete_pas(monkeypatch: pytest.MonkeyPatch) -> None:
    """22/12 : brief, automatisation et réponse tapée partaient chacun de leur côté ; tout passe par la même file."""

    async def scene() -> list[str]:
        v = _FausseVoix()
        a = _agent_qui_parle(monkeypatch, v)
        await asyncio.gather(
            a._play({"text": "Réponse.", "flux": {"texte": "Réponse.", "voix": "x"}}),
            a._a_son_tour("Annonce.", attendre_conversation=True),
            a._a_son_tour("Outil.", attendre_conversation=False),
        )
        return v.dit

    assert sorted(asyncio.run(scene())) == ["Annonce.", "Outil.", "Réponse."]


def test_la_meme_annonce_n_est_faite_qu_une_fois(monkeypatch: pytest.MonkeyPatch) -> None:
    a = _agent_qui_parle(monkeypatch, _FausseVoix())
    assert [a._deja_annonce(x) for x in ("Plex est tombé.", "plex  est tombé.", "Plex est revenu.")] == [False, True, False]


def test_stop_fait_taire_une_annonce_en_attente(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scene() -> tuple[bool, list[str]]:
        v = _FausseVoix("speaking")
        a = _agent_qui_parle(monkeypatch, v)
        t = asyncio.ensure_future(a._a_son_tour("Annonce.", attendre_conversation=True))
        await asyncio.sleep(0.15)
        a._speech_gen += 1
        return await t, v.dit

    assert asyncio.run(scene()) == (True, [])


def test_redemarrer_et_constellation_a_la_voix(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.desktop import cycle, fastpath
    from jarvis_core.socle.util import ui_hook

    vus: list[Any] = []
    monkeypatch.setattr(cycle, "redemarrer", lambda: "REDEMARRE")
    monkeypatch.setattr(ui_hook, "show", lambda genre, **d: not vus.append((genre, d)))  # type: ignore[func-returns-value]
    monkeypatch.setattr(ui_hook, "emit", lambda m: None)
    regles = fastpath._rules()

    async def dire(phrase: str) -> str | None:
        fastpath._RAW, plie = phrase, fastpath._fold(phrase)
        for rx, f in regles:
            if (m := rx.fullmatch(plie)) and f.__name__ in ("redemarrer", "constellation"):
                return await f(m)
        return None

    async def scene() -> None:
        for p in ("Redémarre le corps, s'il te plaît.", "Redémarre ton Core", "Jarvis, redémarre-toi", "redémarre Jarvis", "Tu peux te redémarrer ?", "Relance le Core"):
            assert await dire(p) == "REDEMARRE", p
        for p in ("Redémarre le PC", "Redémarre le Pi du salon", "Redémarrage effectué.", "Relance la musique", "Redémarre"):
            assert await dire(p) is None, p
        for p in ("Affiche ta constellation", "Montre-moi la constellation", "Jarvis, ouvre ta constellation s'il te plaît", "Lance la constellation, s'il te plaît.",
                  "Jarvis, lance l'interface Constellation."):
            assert await dire(p) == "Voici ma constellation.", p
        assert await dire("Ferme la constellation") == "Je la range."

    asyncio.run(scene())
    assert vus[0] == ("constellation", {"montrer": True}) and vus[-1] == ("constellation", {"montrer": False})


def test_la_timeline_remonte_le_fil_jour_par_jour(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json

    from jarvis_core.brain import fil
    from jarvis_core.modules.corps.interface import mondes

    monkeypatch.setattr(fil, "ROOT", tmp_path)
    monkeypatch.setattr(mondes, "FIL_PAQUET", 2)
    for j in ("2026-10-11", "2026-12-21", "2026-12-22"):
        lignes = [{"ts": 1e9 + i, "demande": d, "reponse": "r"} for i, d in enumerate(("[Voix non identifiée] Bonjour", "[Consigne interne] fais", "Quelle heure ?"))]
        (tmp_path / f"{j}.jsonl").write_text("\n".join(json.dumps(x) for x in lignes) + "\nabîmé\n", encoding="utf-8")
    vus, avant = [], ""
    while True:
        r = mondes.fil_avant(avant)
        vus += [j["jour"] for j in r["jours"]]
        assert [m["dit"] for m in r["jours"][0]["moments"]] == ["Bonjour", "Quelle heure ?"]
        if not (avant := r["suite"]):
            break
    assert vus == ["2026-12-22", "2026-12-21", "2026-10-11"]


def test_l_ordre_apres_un_reproche_est_entendu(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.desktop import fastpath
    from jarvis_core.socle.util import ui_hook

    monkeypatch.setattr(ui_hook, "show", lambda *_a, **_k: True)
    monkeypatch.setattr(ui_hook, "emit", lambda m: None)
    dit = "Là, tu commences à, à me saouler, là. J'te demande de lancer l'interface Constellation. Jarvis, lance l'interface Constellation."
    assert asyncio.run(fastpath.try_fast(dit)) == "Voici ma constellation."


@pytest.mark.parametrize("coupe", [False, True])
def test_la_fin_d_une_reponse_a_la_voix_est_signalee(tmp_path: Path, coupe: bool) -> None:
    """22/12 : la présentation demandée à la voix s'arrêtait après son premier chapitre, personne ne disait au Core que c'était fini."""
    vus: list[bool] = []

    async def cerveau(texte: str, dire: prise.Dire) -> None:
        await dire("Premier chapitre.")

    async def scenario(p: prise.PriseVoix, v: Voix) -> tuple[bool, list[bool]]:
        p.apres_voix = vus.append
        await v.envoyer({"type": "phrase", "texte": "Présente-toi", "id": 1})
        await v.jusqua_fin()
        await v.envoyer({"type": "etat", "etat": "speaking"})
        await asyncio.sleep(1.2)
        pendant = not vus                              # rien tant qu'il parle
        await v.envoyer({"type": "etat", "etat": "idle", "coupe": coupe})
        await asyncio.sleep(1.2)
        return pendant, vus

    assert _avec_prise(tmp_path, cerveau, scenario, interrompre=None, entrer=lambda t, loc: True) == (True, [not coupe])


def test_une_seule_etape_en_attente() -> None:
    from jarvis_core.desktop.agent import DesktopAgent

    async def scene() -> int:
        a: Any = object.__new__(DesktopAgent)
        a.loop, n = asyncio.get_running_loop(), []
        a.__dict__["_tour_step"] = lambda: n.append(1)
        a._armer_etape(0.05)
        a._armer_etape(0.05)
        await asyncio.sleep(0.2)
        return len(n)

    assert asyncio.run(scene()) == 1


def test_les_taches_de_fond_ne_sont_pas_ramassees() -> None:
    import gc

    from jarvis_core.socle.util import taches

    async def cas() -> list[int]:
        taches.garder_les_taches(asyncio.get_running_loop())
        fait: list[int] = []

        async def fond() -> None:
            await asyncio.sleep(0.05)
            fait.append(1)

        asyncio.ensure_future(fond())
        await asyncio.sleep(0)
        gc.collect()
        assert len(taches._VIVANTES) >= 1
        await asyncio.sleep(0.15)
        assert not [t for t in taches._VIVANTES if t.done()]
        return fait

    assert asyncio.run(cas()) == [1]
