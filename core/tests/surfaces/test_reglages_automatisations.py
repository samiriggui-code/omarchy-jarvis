"""La rubrique Automatisations qui agit (17/11) : `surfaces/reglages_automatisations.py`, servie par le VRAI serveur des
Paramètres (`reglages_http.demarrer(0)`) sur un jarvis.toml factice, avec une boucle « du Core » dans un fil (comme le
vrai Core : `ui_hook.call_soon`) où tourne un VRAI planificateur (APScheduler), dont l'exécution est remplacée.

- création → le planificateur l'arme tout de suite (sans redémarrage), l'aperçu donne la même échéance ;
- pause puis reprise : désarmée, réarmée ; modification ; suppression (fichier et planificateur) ;
- planificateur coupé : enregistrée, et la réponse le dit ;
- lancement manuel : la garde voit l'origine LOCAL (pas PLANIFIE), l'historique le note ;
- jamais d'action critique, jamais d'accord contourné : l'outil n'est jamais appelé, la page reçoit la raison ;
- refusé quand l'appel est relayé depuis un appareil, ou sans jeton ; expert coupé : refus clair ;
- « lancer maintenant » d'un persona et d'un expert : la mission part avec leur consigne et la destination choisie.
Aucun modèle appelé (mission factice), aucun service ni minuteur systemd, aucun réseau.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import sys
import threading
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.automatisation import declencheurs as D
from jarvis_core.automatisation import execution as E
from jarvis_core.automatisation import modele as A
from jarvis_core.automatisation import planificateur as PL
from jarvis_core.automatisation import sources as S
from jarvis_core.brain import evenements, missions, routines
from jarvis_core.brain.missions import SCENE
from jarvis_core.modules.famille.personas import personas as PE
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.util import ui_hook
from jarvis_core.surfaces import reglages_automatisations as RA
from jarvis_core.surfaces import reglages_http as H
from jarvis_core.surfaces import reglages_lecture as L
from jarvis_core.surfaces.uiproxy import UI_ORIGINS

CRITIQUE = "vps"  # comme tests/automatisation/test_automatisation.py
CRITIQUE_ARGS = {"action": sorted(garde.actions_critiques(CRITIQUE))[0]}
ACCORD, ACCORD_ARGS = "whatsapp", {"act": "message"}
LECTURE = next(
    o.nom for m in M.modules() for o in m.outils if o.risque == M.LECTURE and not o.garde_fous and o.nom not in SCENE
)
CRON = "cron:0 7 * * 1-5"


@pytest.fixture
def core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """Le serveur des Paramètres, une boucle « du Core » dans un fil, un planificateur en marche dans cette boucle."""
    toml = tmp_path / "jarvis.toml"
    toml.write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(toml))
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "auto"))
    monkeypatch.setenv("JARVIS_ROUTINES_DIR", str(tmp_path / "routines"))
    monkeypatch.setattr(S, "depuis_minuteurs", lambda: [])

    async def faux_systemctl(*argv: str) -> tuple[int, str]:
        return 0, "[]"

    monkeypatch.setattr(S, "lancer_cmd", faux_systemctl)
    monkeypatch.setattr(evenements, "JOURNAL", tmp_path / "evenements.jsonl")
    monkeypatch.setattr(evenements, "_boucle", None)
    monkeypatch.setattr(ui_hook, "announce", None)
    monkeypatch.setattr(ui_hook, "emit", None)
    monkeypatch.setattr(E, "notification_bureau", lambda titre, texte: True)
    critique.reset()
    owner_gate.reset()
    garde.reset()
    L.oublier()

    boucle = asyncio.new_event_loop()
    fil = threading.Thread(target=boucle.run_forever, daemon=True)
    fil.start()
    monkeypatch.setattr(ui_hook, "call_soon", lambda fn: boucle.call_soon_threadsafe(fn))
    executions: list[str] = []

    async def executer(a: A.Automatisation, **kw: Any) -> tuple[str, str]:
        executions.append(a.id)
        return A.TERMINEE, ""

    plan = PL.Planificateur(executer=executer)

    async def demarrer() -> None:
        plan.demarrer()

    asyncio.run_coroutine_threadsafe(demarrer(), boucle).result(5)
    monkeypatch.setattr(PL, "_PLANIFICATEUR", plan)
    srv = H.demarrer(0)
    yield {"port": srv.server_address[1], "plan": plan, "boucle": boucle, "toml": toml}
    srv.shutdown()
    srv.server_close()

    async def arreter() -> None:
        plan.arreter()

    asyncio.run_coroutine_threadsafe(arreter(), boucle).result(5)
    boucle.call_soon_threadsafe(boucle.stop)
    fil.join(5)
    boucle.close()
    owner_gate.reset()
    garde.reset()


def appel(
    port: int, methode: str, chemin: str, corps: Any = None, entetes: dict[str, str] | None = None
) -> tuple[int, dict[str, Any]]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=40)
    h = {"Host": f"127.0.0.1:{port}", "Origin": UI_ORIGINS[0], **(entetes or {})}
    brut = None
    if corps is not None:
        brut = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def ecrire(port: int, chemin: str, corps: Any) -> tuple[int, dict[str, Any]]:
    return appel(port, "POST", chemin, corps, {"X-Jarvis-Jeton": H.jeton()})


def creer(port: int, **plus: Any) -> dict[str, Any]:
    corps = {
        "nom": "météo du matin",
        "declencheur": CRON,
        "action": {"type": A.PHRASE, "texte": "dis-moi le temps qu'il fera"},
        "destination": A.NOTIFICATION,
        **plus,
    }
    code, r = ecrire(port, "/automatisations", corps)
    assert code == 200, r
    return dict(r["automatisation"])


def outil_range(outil: str, args: dict[str, Any]) -> A.Automatisation:
    a = A.Automatisation(
        id=A.nouvel_id(), declencheur=CRON, action=A.Action(A.OUTIL, outil=outil, arguments=args), nom="essai"
    )
    a.destination = A.AUCUNE
    A.valider(a)
    A.sauver({a.id: a})
    return a


def espion_outil(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    appels: list[dict[str, Any]] = []

    class Outil:
        async def handler(self, args: dict[str, Any]) -> dict[str, Any]:
            appels.append(args)
            return {"content": [{"type": "text", "text": "il fera beau"}]}

    monkeypatch.setattr(E, "_outil_du_registre", lambda nom: Outil())
    return appels


def fausses_missions(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    lancees: list[dict[str, str]] = []

    class G:
        def lancer(self, titre: str, consigne: str, origine: str = "", expert: str = "") -> Any:
            lancees.append({"titre": titre, "consigne": consigne, "origine": origine, "expert": expert})
            return SimpleNamespace(id=f"m-{len(lancees)}")

    async def pret() -> G:
        return G()

    monkeypatch.setattr(missions, "pret", pret)
    return lancees


# ── Créer, voir l'échéance, mettre en pause, modifier, supprimer ─────────────────────────────────────────────────────
def test_creation_armee_sans_redemarrage(core: dict[str, Any]) -> None:
    port, plan = core["port"], core["plan"]
    x = creer(port)
    assert x["source"] == A.AUTOMATISATIONS and x["modifiable"] and x["lancable"] and x["prochaine"]
    assert A.charger()[x["id"]].declencheur == CRON
    prochaine = plan.prochaines()[x["id"]]  # armée par le vrai planificateur, sans redémarrage
    assert prochaine is not None and prochaine == D.prochaines(CRON, 1)[0]
    code, ap = appel(port, "GET", "/automatisations/apercu?" + urllib.parse.urlencode({"declencheur": CRON, "n": 2}))
    assert code == 200 and ap["prochaines"][0] == prochaine.isoformat(timespec="minutes") and len(ap["prochaines"]) == 2
    assert appel(port, "GET", "/automatisations/apercu?declencheur=cron%3A0+25+*+*+*")[0] == 400
    assert A.historique(x["id"])[0]["origine"] == "local"
    liste = appel(port, "GET", "/automatisations")[1]
    assert liste["en_marche"] is True and [y["id"] for y in liste["liste"] if y["source"] == A.AUTOMATISATIONS] == [
        x["id"]
    ]


def test_creation_invalide_et_planificateur_coupe(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    port = core["port"]
    assert (
        ecrire(port, "/automatisations", {"declencheur": "toutes les heures", "action": {"type": "phrase"}})[0] == 400
    )
    assert ecrire(port, "/automatisations", {"declencheur": CRON, "pirate": 1})[0] == 400
    monkeypatch.setattr(PL, "_PLANIFICATEUR", None)
    code, r = ecrire(
        port, "/automatisations", {"declencheur": "interval:2h", "action": {"type": "phrase", "texte": "fais le point"}}
    )
    assert code == 200 and "coupé" in r["planificateur"] and "coupé" in r["message"]
    assert r["automatisation"]["id"] in A.charger()  # enregistrée quand même


def test_pause_reprise_modification_suppression(core: dict[str, Any]) -> None:
    port, plan = core["port"], core["plan"]
    aid = creer(port)["id"]
    assert ecrire(port, f"/automatisations/{aid}", {"actif": False})[0] == 200
    assert A.charger()[aid].actif is False and aid not in plan.prochaines()
    assert ecrire(port, f"/automatisations/{aid}", {"actif": True})[0] == 200
    assert aid in plan.prochaines()
    code, r = ecrire(port, f"/automatisations/{aid}", {"declencheur": "cron:30 8 * * *", "destination": A.ECRAN})
    assert code == 200 and A.charger()[aid].destination == A.ECRAN
    assert plan.prochaines()[aid] == D.prochaines("cron:30 8 * * *", 1)[0]
    code, r = ecrire(port, f"/automatisations/{aid}/supprimer", {})
    assert code == 200 and aid not in A.charger() and aid not in plan.prochaines()
    assert ecrire(port, f"/automatisations/{aid}/supprimer", {})[0] == 404


# ── Lancer maintenant ────────────────────────────────────────────────────────────────────────────────────────────────
def test_lancement_manuel_origine_locale(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    appels = espion_outil(monkeypatch)
    origines: list[str | None] = []
    vrai = garde.verdict_appel

    def verdict(outil: str, args: Any, origine: str | None = None) -> Any:
        origines.append(origine)
        return vrai(outil, args, origine)

    monkeypatch.setattr(garde, "verdict_appel", verdict)
    a = outil_range(LECTURE, {"q": 1})
    code, r = ecrire(core["port"], f"/automatisations/{a.id}/lancer", {})
    assert code == 200 and r["ok"] and "il fera beau" in r["message"], r
    assert origines == [garde.LOCAL] and appels == [{"q": 1}]
    assert A.historique(a.id)[0]["origine"] == garde.LOCAL
    # Le planificateur, lui, garde PLANIFIE (chemin inchangé).
    asyncio.run(E.executer(a))
    assert origines[-1] == garde.PLANIFIE


@pytest.mark.parametrize(("outil", "args"), [(CRITIQUE, CRITIQUE_ARGS), (ACCORD, ACCORD_ARGS)])
def test_critique_ou_accord_jamais_fait(
    core: dict[str, Any], monkeypatch: pytest.MonkeyPatch, outil: str, args: dict[str, Any]
) -> None:
    appels = espion_outil(monkeypatch)
    a = outil_range(outil, args)
    code, r = ecrire(core["port"], f"/automatisations/{a.id}/lancer", {})
    assert code == 409 and r["ok"] is False and r["erreur"].startswith("refusée"), r
    assert appels == []  # l'outil n'a jamais été appelé
    # Même visage reconnu à la seconde : l'accord ne se donne pas d'un clic.
    monkeypatch.setattr(critique, "visage_recent", lambda: True)
    assert ecrire(core["port"], f"/automatisations/{a.id}/lancer", {})[0] == 409 and appels == []


def test_routine_se_lance_rappel_non(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    lancees: list[tuple[str, bool]] = []

    async def declencher(rid: str, *, manuel: bool = False) -> tuple[str, str]:
        lancees.append((rid, manuel))
        return routines.LANCEE, "m-1"

    monkeypatch.setattr(routines, "charger", lambda: {"r-essai": object()})
    monkeypatch.setattr(routines, "declencher", declencher)
    assert ecrire(core["port"], "/automatisations/r-essai/lancer", {})[0] == 200 and lancees == [("r-essai", True)]
    assert ecrire(core["port"], "/automatisations/r-essai", {"actif": False})[0] == 404  # pas de pause ici
    assert ecrire(core["port"], "/automatisations/jarvis-rappel-1/lancer", {})[0] == 404


def test_persona_lance_maintenant(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    lancees = fausses_missions(monkeypatch)
    code, r = ecrire(
        core["port"], "/personas/prof/lancer", {"consigne": "Révise les tables de 7", "destination": "ecran"}
    )
    assert code == 200 and r["ok"] and "à l'écran" in r["message"], r
    [m] = lancees
    assert PE.bloc_persona(PE.personas()["prof"]) in m["consigne"] and "Révise les tables de 7" in m["consigne"]
    aid = m["origine"].removeprefix("automatisation:")
    assert aid.startswith("manuel-") and aid not in A.charger()  # jamais rangée dans le fichier
    assert E._manuelles[aid].destination == A.ECRAN  # son résultat ira à l'écran
    assert ecrire(core["port"], "/personas/prof/lancer", {"consigne": " "})[0] == 400
    assert ecrire(core["port"], "/personas/inconnu/lancer", {"consigne": "x"})[0] == 404


def test_expert_coupe_refus_clair(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    lancees = fausses_missions(monkeypatch)
    code, r = ecrire(core["port"], "/experts/dev/lancer", {"consigne": "fais le point sur le dépôt"})
    assert code == 409 and "experts sont coupés" in r["erreur"] and lancees == []
    corps = {"declencheur": CRON, "action": {"type": "phrase", "texte": "x", "expert": "dev"}}
    assert ecrire(core["port"], "/automatisations", corps)[0] == 400
    core["toml"].write_text("[cerveau]\nexperts = true\n\n[experts]\ndev = false\n", encoding="utf-8")
    code, r = ecrire(core["port"], "/experts/dev/lancer", {"consigne": "fais le point sur le dépôt"})
    assert code == 409 and "coupé" in r["erreur"] and lancees == []
    core["toml"].write_text("[cerveau]\nexperts = true\n", encoding="utf-8")
    code, r = ecrire(core["port"], "/experts/dev/lancer", {"consigne": "fais le point sur le dépôt"})
    assert code == 200 and len(lancees) == 1 and "fais le point sur le dépôt" in lancees[0]["consigne"], r


# ── Qui peut écrire ──────────────────────────────────────────────────────────────────────────────────────────────────
ECRITURES = (
    "/automatisations",
    "/automatisations/a-1",
    "/automatisations/a-1/lancer",
    "/automatisations/a-1/supprimer",
    "/personas/prof/lancer",
    "/experts/dev/lancer",
)


@pytest.mark.parametrize("chemin", ECRITURES)
def test_refus_relaye_ou_sans_jeton(core: dict[str, Any], monkeypatch: pytest.MonkeyPatch, chemin: str) -> None:
    lancees = fausses_missions(monkeypatch)
    corps = {"declencheur": CRON, "consigne": "x"}
    marque = {H.ENTETE_APPAREIL: "tablette-1", "X-Jarvis-Jeton": H.jeton()}
    assert appel(core["port"], "POST", chemin, corps, marque)[0] == 403
    assert appel(core["port"], "POST", chemin, corps)[0] == 403  # sans jeton
    assert appel(core["port"], "POST", chemin, corps, {"Origin": "https://exemple.com"})[0] == 403
    assert A.charger() == {} and lancees == []
    assert appel(core["port"], "GET", "/automatisations/apercu?declencheur=interval%3A1h", entetes=marque)[0] == 403


def test_evenements_connus(core: dict[str, Any]) -> None:
    evenements.publier("imprimante", "finie", "Impression finie.")
    evenements.publier(D.SOURCE_PROPRE, "resultat", "jamais proposé")
    code, r = appel(core["port"], "GET", "/evenements/connus")
    chaines = {e["declencheur"] for e in r["evenements"]}
    assert code == 200 and "evenement:plex/hors_ligne" in chaines and "evenement:imprimante/finie" in chaines
    assert not any(c.startswith(f"evenement:{D.SOURCE_PROPRE}") for c in chaines)
    assert all(D.analyser(c) for c in chaines)
    assert {s for s, _, _ in RA.CATALOGUE} <= {e["source"] for e in r["evenements"]}
