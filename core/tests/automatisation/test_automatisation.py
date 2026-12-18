"""Les automatisations (chantier « Jarvis structuré », étape 8B) : `automatisation/`.

- les déclencheurs : prochaines échéances de cron:, interval:, date: (une fois, passée = rien), evenement: (pas
  d'horloge) ; les chaînes invalides refusées avec leur raison ; les horaires des routines (systemd) traduits en cron:
  avec les mêmes échéances que systemd (jour du mois ET jour de semaine) ;
- la garde : un outil planifié passe par elle avec l'origine PLANIFIE ; une action critique ou à accord est refusée et
  l'outil n'est jamais appelé ; une lecture passe ;
- la destination : voix, notification (téléphone, sinon bureau), écran, aucune ; ce qui n'a été rendu nulle part est
  gardé pour le retour du propriétaire ;
- le planificateur : coupé par défaut ; il arme les tâches actives, désarme une date manquée, suit les évènements (pas
  ceux des automatisations) ; le module de l'outil est coupé tant que le réglage est faux ;
- l'interface unique : routines, rappels et minuteurs vus dans le même modèle ; l'outil demande l'accord pour créer.
Aucun modèle appelé, aucun service ni minuteur systemd démarré, aucun réseau.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.automatisation import declencheurs as D
from jarvis_core.automatisation import execution as E
from jarvis_core.automatisation import modele as Mo
from jarvis_core.automatisation import planificateur as P
from jarvis_core.automatisation import sources as S
from jarvis_core.brain import evenements, routines
from jarvis_core.brain.missions import SCENE
from jarvis_core.socle.registre import modules as M
from jarvis_core.socle.securite import critique, garde, owner_gate
from jarvis_core.socle.util import ui_hook

PARIS = ZoneInfo("Europe/Paris")
MARDI_MIDI = dt.datetime(2026, 11, 17, 12, 0, tzinfo=PARIS)  # mardi 17 novembre 2026
CRITIQUE = "vps"  # comme tests/socle/test_garde.py
CRITIQUE_ARGS = {"action": sorted(garde.actions_critiques(CRITIQUE))[0]}
ACCORD, ACCORD_ARGS = "whatsapp", {"act": "message"}
LECTURE = next(
    o.nom for m in M.modules() for o in m.outils if o.risque == M.LECTURE and not o.garde_fous and o.nom not in SCENE
)


@pytest.fixture(autouse=True)
def _propre(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "automatisations"))
    monkeypatch.setenv("JARVIS_ROUTINES_DIR", str(tmp_path / "routines"))
    monkeypatch.delenv(P.REGLAGE, raising=False)
    monkeypatch.setattr(evenements, "JOURNAL", tmp_path / "evenements.jsonl")
    monkeypatch.setattr(ui_hook, "announce", None)
    monkeypatch.setattr(ui_hook, "emit", None)
    monkeypatch.setattr(routines, "avant_execution", lambda: None)
    critique.reset()
    owner_gate.reset()
    garde.reset()
    yield
    owner_gate.reset()
    garde.reset()


def _auto(declencheur: str = "cron:0 7 * * 1-5", **kw: Any) -> Mo.Automatisation:
    action = kw.pop("action", Mo.Action(Mo.PHRASE, texte="dis-moi le temps qu'il fera"))
    return Mo.Automatisation(id=kw.pop("id", Mo.nouvel_id()), declencheur=declencheur, action=action, **kw)


# ── Les déclencheurs ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_cron_jours_ouvres() -> None:
    p = D.prochaines("cron:0 7 * * 1-5", 4, MARDI_MIDI, PARIS)
    assert [x.isoformat() for x in p] == [
        "2026-11-18T07:00:00+01:00",
        "2026-11-19T07:00:00+01:00",
        "2026-11-20T07:00:00+01:00",
        "2026-11-23T07:00:00+01:00",  # le week-end est sauté
    ]


def test_cron_dimanche_unix_0_et_7() -> None:
    attendu = [dt.datetime(2026, 11, 22, 9, 0, tzinfo=PARIS), dt.datetime(2026, 11, 29, 9, 0, tzinfo=PARIS)]
    assert D.prochaines("cron:0 9 * * 0", 2, MARDI_MIDI, PARIS) == attendu
    assert D.prochaines("cron:0 9 * * 7", 2, MARDI_MIDI, PARIS) == attendu


def test_intervalle_et_durees() -> None:
    assert (
        D.duree_s("90") == 90 and D.duree_s("15m") == 900 and D.duree_s("1h30m") == 5400 and D.duree_s("2j") == 172800
    )
    p = D.prochaines("interval:1h30m", 3, MARDI_MIDI, PARIS)
    assert [x - MARDI_MIDI for x in p] == [dt.timedelta(minutes=90 * k) for k in (1, 2, 3)]


def test_date_une_seule_fois() -> None:
    assert D.prochaines("date:2026-11-18T07:00", 3, MARDI_MIDI, PARIS) == [
        dt.datetime(2026, 11, 18, 7, 0, tzinfo=PARIS)
    ]
    assert D.prochaines("date:2026-11-01T07:00", 3, MARDI_MIDI, PARIS) == []  # passée : rien
    assert D.analyser("date:2026-11-18T07:00").unique


def test_evenement_sans_horloge() -> None:
    d = D.analyser("evenement:plex/hors_ligne")
    assert d.evenement() == ("plex", "hors_ligne")
    assert D.prochaines("evenement:plex", 3, MARDI_MIDI, PARIS) == []


@pytest.mark.parametrize(
    "chaine",
    [
        "",
        "toutes les heures",
        "foo:1",
        "cron:",
        "cron:0 7 * *",  # quatre champs
        "cron:0 25 * * *",  # heure 25
        "cron:0 7 * * 8",  # jour de semaine 8
        "interval:0",  # boucle folle
        f"interval:{D.INTERVALLE_MIN_S - 1}",
        "interval:dix minutes",
        "date:demain",
        "evenement:Plex",  # majuscules
        f"evenement:{D.SOURCE_PROPRE}/resultat",  # une automatisation ne se déclenche pas sur une automatisation
    ],
)
def test_declencheurs_invalides(chaine: str) -> None:
    with pytest.raises(D.DeclencheurInvalide):
        D.analyser(chaine)


@pytest.mark.parametrize(
    ("dit", "attendu"),
    [
        ("du lundi au vendredi à 7 h 30", dt.datetime(2026, 11, 18, 7, 30, tzinfo=PARIS)),
        ("tous les lundis à 8 h", dt.datetime(2026, 11, 23, 8, 0, tzinfo=PARIS)),
        ("le week-end à 9 h", dt.datetime(2026, 11, 21, 9, 0, tzinfo=PARIS)),
        ("le 1er de chaque mois à 9 h", dt.datetime(2026, 12, 1, 9, 0, tzinfo=PARIS)),
        ("chaque premier lundi du mois à 8 h", dt.datetime(2026, 12, 7, 8, 0, tzinfo=PARIS)),  # ET, comme systemd
        ("toutes les 3 heures", dt.datetime(2026, 11, 17, 15, 0, tzinfo=PARIS)),
        ("toutes les heures", dt.datetime(2026, 11, 17, 13, 0, tzinfo=PARIS)),
        ("chaque soir à 22 h", dt.datetime(2026, 11, 17, 22, 0, tzinfo=PARIS)),
    ],
)
def test_horaires_des_routines_en_cron(dit: str, attendu: dt.datetime) -> None:
    oncalendar, _ = routines.horaire(dit)  # la vraie fonction des routines, pas une copie
    cron = D.depuis_oncalendar(oncalendar)
    assert cron.startswith("cron:"), oncalendar
    assert D.prochaines(cron, 1, MARDI_MIDI, PARIS) == [attendu]


def test_oncalendar_inconnu_pas_traduit() -> None:
    assert D.depuis_oncalendar("Mon,Wed 2026-*-* 08:00:00 Europe/Paris") == ""
    assert D.depuis_oncalendar("weekly") == ""


# ── Le modèle et son fichier ─────────────────────────────────────────────────────────────────────────────────────────
def test_valider() -> None:
    Mo.valider(_auto())
    Mo.valider(_auto("interval:30m", action=Mo.Action(Mo.OUTIL, outil=LECTURE), destination=Mo.ECRAN))
    for mauvais in (
        _auto(action=Mo.Action(Mo.PHRASE, texte="")),
        _auto(action=Mo.Action(Mo.PHRASE, texte="x" * (Mo.PHRASE_MAX + 1))),
        _auto(action=Mo.Action(Mo.OUTIL, outil="outil_qui_n_existe_pas")),
        _auto(action=Mo.Action("courriel", texte="?")),
        _auto(action=Mo.Action(Mo.PHRASE, texte="fais le point", expert="expert_inconnu")),
        _auto(destination="pigeon"),
        _auto("interval:0"),
        _auto(nom="n" * (Mo.NOM_MAX + 1)),
    ):
        with pytest.raises(Mo.AutomatisationInvalide):
            Mo.valider(mauvais)


def test_fichier_lisible_et_historique() -> None:
    a = _auto(nom="météo", destination=Mo.NOTIFICATION)
    Mo.sauver({a.id: a})
    brut = json.loads((Mo.dossier() / "automatisations.json").read_text(encoding="utf-8"))
    assert brut[0]["declencheur"] == "cron:0 7 * * 1-5" and brut[0]["action"]["type"] == Mo.PHRASE
    assert "source" not in brut[0]
    relu = Mo.charger()[a.id]
    assert relu.en_dict() == a.en_dict()
    Mo.noter(a.id, Mo.LANCEE, "essai")
    assert Mo.historique(a.id)[0]["issue"] == Mo.LANCEE
    assert Mo.charger()[a.id].derniere_issue == Mo.LANCEE


# ── La garde : origine PLANIFIE ──────────────────────────────────────────────────────────────────────────────────────
def _espion(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    appels: list[dict[str, Any]] = []

    class Outil:
        async def handler(self, args: dict[str, Any]) -> dict[str, Any]:
            appels.append(args)
            return {"content": [{"type": "text", "text": "il fera beau\ndétail"}]}

    monkeypatch.setattr(E, "_outil_du_registre", lambda nom: Outil())
    return appels


@pytest.mark.parametrize(("outil", "args"), [(CRITIQUE, CRITIQUE_ARGS), (ACCORD, ACCORD_ARGS)])
def test_garde_refuse_critique_et_accord_planifies(
    monkeypatch: pytest.MonkeyPatch, outil: str, args: dict[str, Any]
) -> None:
    appels = _espion(monkeypatch)
    a = _auto(action=Mo.Action(Mo.OUTIL, outil=outil, arguments=args), destination=Mo.AUCUNE)
    Mo.sauver({a.id: a})
    v = E.verdict(a)
    assert v.refuse and v.raison
    # Même avec le visage reconnu et l'accord donné à la voix, une tâche planifiée ne passe pas.
    etat = garde.Etat(visage_recent=True, accord=True)
    assert garde.decider(outil, args, garde.PLANIFIE, etat).refuse
    issue, detail = asyncio.run(E.executer(a))
    assert issue == Mo.REFUSEE and detail == v.raison
    assert appels == []  # l'outil n'a jamais été appelé
    assert Mo.historique(a.id)[0]["issue"] == Mo.REFUSEE


def test_garde_laisse_passer_une_lecture(monkeypatch: pytest.MonkeyPatch) -> None:
    appels = _espion(monkeypatch)
    a = _auto(action=Mo.Action(Mo.OUTIL, outil=LECTURE, arguments={"q": 1}), destination=Mo.AUCUNE, nom="essai")
    Mo.sauver({a.id: a})
    assert not E.verdict(a).refuse
    issue, detail = asyncio.run(E.executer(a))
    assert (issue, appels) == (Mo.TERMINEE, [{"q": 1}])
    assert detail.startswith("il fera beau")


def test_en_pause_et_crochet(monkeypatch: pytest.MonkeyPatch) -> None:
    appels = _espion(monkeypatch)
    a = _auto(action=Mo.Action(Mo.OUTIL, outil=LECTURE), actif=False)
    assert asyncio.run(E.executer(a))[0] == Mo.IGNOREE
    monkeypatch.setenv("JARVIS_ROUTINES_ATTENTE_S", "0")
    monkeypatch.setattr(routines, "avant_execution", lambda: "une présentation est en cours")
    a.actif = True
    assert asyncio.run(E.executer(a)) == (Mo.REPORTEE, "une présentation est en cours")
    assert appels == []


# ── La destination ───────────────────────────────────────────────────────────────────────────────────────────────────
class _Canaux:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, *, present: bool = True, ntfy: bool = False) -> None:
        from jarvis_core.modules.communication.messages import ntfy_tools

        self.voix: list[str] = []
        self.ecran: list[dict[str, Any]] = []
        self.ntfy: list[str] = []
        self.bureau: list[str] = []

        async def presence() -> bool:
            return present

        async def announce(texte: str) -> None:
            self.voix.append(texte)

        monkeypatch.setattr(routines, "presence", presence)
        monkeypatch.setattr(ui_hook, "announce", announce)
        monkeypatch.setattr(ntfy_tools, "disponible", lambda: ntfy)
        self.publies: list[Any] = []

        def envoyer(titre: str, texte: str, **kw: Any) -> tuple[bool, str]:
            self.ntfy.append(texte)
            return True, ""

        def bureau(titre: str, texte: str) -> bool:
            self.bureau.append(texte)
            return True

        def publier(*a: Any, **kw: Any) -> None:
            self.publies.append((a, kw))

        monkeypatch.setattr(ntfy_tools, "envoyer", envoyer)
        monkeypatch.setattr(E, "notification_bureau", bureau)
        monkeypatch.setattr(evenements, "publier", publier)

    def ecran_branche(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from jarvis_core.modules.corps.interface import display_tools

        class Display:
            async def handler(inner, args: dict[str, Any]) -> dict[str, Any]:
                self.ecran.append(args)
                return {}

        monkeypatch.setattr(ui_hook, "emit", lambda ev: None)
        monkeypatch.setattr(display_tools, "display", Display())


async def _rendre(destination: str) -> list[str]:
    canaux = await E.rendre(destination, "Automatisation · essai", "Votre automatisation : il fera beau", "détail")
    await asyncio.sleep(0)  # l'annonce et l'affichage partent en tâche de fond
    return canaux


def test_destination_voix(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch)
    assert asyncio.run(_rendre(Mo.VOIX)) == ["voix"]
    assert c.voix == ["Votre automatisation : il fera beau"] and not c.ntfy and not c.bureau
    assert c.publies[0][1]["priorite"] == 1  # noté seulement : déjà dit


def test_destination_voix_absent_passe_au_telephone(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch, present=False, ntfy=True)
    assert asyncio.run(_rendre(Mo.VOIX)) == ["téléphone"]
    assert c.voix == [] and c.ntfy == ["détail"]


def test_destination_notification_sans_ntfy(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch)
    assert asyncio.run(_rendre(Mo.NOTIFICATION)) == ["notification"]
    assert c.voix == [] and c.bureau == ["détail"]


def test_destination_ecran(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch)
    c.ecran_branche(monkeypatch)
    assert asyncio.run(_rendre(Mo.ECRAN)) == ["écran"]
    assert c.ecran[0]["panels"][0]["text"] == "détail" and c.voix == []


def test_destination_ecran_sans_hud(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch)
    assert asyncio.run(_rendre(Mo.ECRAN)) == ["notification"]
    assert c.bureau == ["détail"]


def test_destination_aucune(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch)
    assert asyncio.run(_rendre(Mo.AUCUNE)) == []
    assert not (c.voix or c.ntfy or c.bureau or c.publies)


def test_rien_de_possible_garde_pour_le_retour(monkeypatch: pytest.MonkeyPatch) -> None:
    c = _Canaux(monkeypatch, present=False)
    monkeypatch.setattr(E, "notification_bureau", lambda titre, texte: False)
    assert asyncio.run(_rendre(Mo.VOIX)) == ["bus"]
    assert c.publies[0][1]["priorite"] == 3  # dit au retour par le veilleur


def test_rendre_mission(monkeypatch: pytest.MonkeyPatch) -> None:

    from jarvis_core.brain import missions

    c = _Canaux(monkeypatch)
    monkeypatch.setattr(missions, "tracer", lambda m: False)
    a = _auto(nom="météo", destination=Mo.VOIX)
    Mo.sauver({a.id: a})
    m = missions.Mission(
        id="m1",
        titre="Automatisation · météo",
        consigne="dis-moi le temps qu'il fera",
        etat=missions.TERMINEE,
        resultat="Il fera beau.\nDétail",
        origine=f"automatisation:{a.id}",
    )

    async def go() -> list[str]:
        canaux = await missions.notifier(m)  # le vrai point d'entrée de la fin d'une mission
        await asyncio.sleep(0)
        return canaux

    assert asyncio.run(go()) == ["voix"]
    assert c.voix == ["Votre automatisation « météo » : Il fera beau."]
    assert Mo.historique(a.id)[0]["issue"] == Mo.TERMINEE


# ── Le planificateur et le réglage ───────────────────────────────────────────────────────────────────────────────────
def test_coupe_par_defaut() -> None:
    from jarvis_core.brain import omarchy_tools as O

    assert not P.actif() and P.demarrer() is False
    assert P.recharger() == []
    assert not M.actif("automatisations") and "automatisations" in M.coupes()
    assert "automatisations" not in [t.name for t in O.TOOLS]
    assert "automatisations" in [t.name for t in O.tous()]
    ok, raison = M.basculer("automatisations", True)
    assert not ok and "veilleur.automatisations" in raison


def test_allume_par_le_reglage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(P.REGLAGE, "1")
    assert P.actif() and M.actif("automatisations") and "automatisations" not in M.coupes()


def test_planificateur_arme_et_desarme() -> None:
    recurrente = _auto("cron:0 7 * * 1-5")
    en_pause = _auto("interval:1h", actif=False)
    manquee = _auto("date:2026-11-10T07:00")
    a_venir = _auto("date:2026-11-18T07:00")
    sur_evenement = _auto("evenement:plex/hors_ligne")
    Mo.sauver({a.id: a for a in (recurrente, en_pause, manquee, a_venir, sur_evenement)})

    async def go() -> tuple[list[str], dict[str, Any]]:
        p = P.Planificateur(executer=lambda a: asyncio.sleep(0), fuseau=PARIS)
        from apscheduler.schedulers.asyncio import AsyncIOScheduler

        p._sched = AsyncIOScheduler(timezone=PARIS)
        p._sched.start(paused=True)
        try:
            arme = p.recharger(maintenant=MARDI_MIDI)
            return arme, p.prochaines()
        finally:
            p._sched.shutdown(wait=False)

    arme, prochaines = asyncio.run(go())
    assert sorted(arme) == sorted([recurrente.id, a_venir.id])
    assert prochaines[a_venir.id] == dt.datetime(2026, 11, 18, 7, 0, tzinfo=PARIS)
    relues = Mo.charger()
    assert not relues[manquee.id].actif and relues[manquee.id].derniere_issue == Mo.MANQUEE


def test_planificateur_evenements() -> None:
    plex = _auto("evenement:plex/hors_ligne")
    tout_plex = _auto("evenement:plex")
    reseau = _auto("evenement:reseau")
    Mo.sauver({a.id: a for a in (plex, tout_plex, reseau)})
    faites: list[str] = []

    async def executer(a: Mo.Automatisation) -> None:
        faites.append(a.id)

    async def go() -> None:
        p = P.Planificateur(executer=executer, fuseau=PARIS)
        await p._sur_evenement(evenements.Evenement("plex", "hors_ligne", "Plex ne répond plus"))
        await p._sur_evenement(evenements.Evenement(D.SOURCE_PROPRE, "resultat", "x"))
        await asyncio.sleep(0)

    asyncio.run(go())
    assert sorted(faites) == sorted([plex.id, tout_plex.id])


# ── L'interface unique et l'outil ────────────────────────────────────────────────────────────────────────────────────
def test_vue_unique(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.modules.communication.agenda.reminder_tools import SCRIPT

    a = _auto(nom="météo")
    Mo.sauver({a.id: a})
    oncal, dit = routines.horaire("tous les lundis à 8 h")
    r = routines.Routine(id="r261117-abcd", texte="fais le point sur le projet", horaire=dit, oncalendar=oncal)
    routines.sauver({r.id: r})
    fin = MARDI_MIDI + dt.timedelta(hours=3)

    async def faux(*argv: str) -> tuple[int, str]:
        if "list-timers" in argv:
            return 0, json.dumps(
                [
                    {"next": int(fin.timestamp() * 1e6), "unit": "jarvis-rappel-1.timer"},
                    {"next": 1, "unit": "jarvis-temp-log.timer"},
                ]
            )
        return 0, f"Id=jarvis-rappel-1.service\nDescription={SCRIPT} appeler le garage\n"

    monkeypatch.setattr(S, "lancer_cmd", faux)
    tout = {x.source: x for x in asyncio.run(S.toutes())}
    assert set(tout) == {Mo.AUTOMATISATIONS, Mo.ROUTINES, Mo.RAPPELS}
    assert tout[Mo.ROUTINES].declencheur == "cron:0 8 * * mon" and not tout[Mo.ROUTINES].modifiable
    assert tout[Mo.RAPPELS].action.texte == "appeler le garage"
    assert tout[Mo.RAPPELS].declencheur == f"date:{fin.astimezone().replace(tzinfo=None).isoformat()}"  # heure locale


def _outil(args: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.automatisation.outils import automatisations

    async def go() -> dict[str, Any]:
        r: dict[str, Any] = await automatisations.handler(dict(args))
        return r

    return asyncio.run(go())


def test_outil_creer_demande_l_accord(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.socle.util import _proc

    monkeypatch.setattr(_proc, "_child", lambda: False)
    monkeypatch.setattr("jarvis_core.automatisation.outils._child", lambda: False)
    args = {"action": "creer", "declencheur": "cron:0 7 * * 1-5", "phrase": "dis-moi la météo", "destination": "voix"}
    r = _outil(args)
    texte = r["content"][0]["text"]
    assert "RIEN N'EST FAIT" in texte and Mo.charger() == {}
    owner_gate.heard("oui, vas-y")
    r = _outil(args)
    assert "créée" in r["content"][0]["text"], r
    (cree,) = Mo.charger().values()
    assert cree.action.texte == "dis-moi la météo" and cree.declencheur == "cron:0 7 * * 1-5"
    # La garde refuse l'outil lui-même à une tâche planifiée (personne pour dire oui).
    assert garde.decider("automatisations", {"action": "creer"}, garde.PLANIFIE, garde.Etat()).refuse


def test_outil_refuse_a_un_enfant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("jarvis_core.automatisation.outils._child", lambda: True)
    r = _outil({"action": "supprimer", "automatisation": "x"})
    assert r.get("is_error") and Mo.charger() == {}
