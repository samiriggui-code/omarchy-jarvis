"""La rubrique « Personas » de la page Paramètres : `surfaces/reglages_personas.py`, servie par le VRAI serveur des
Paramètres (`reglages_http.demarrer(0)`, 127.0.0.1) sur un jarvis.toml factice.

- GET /personas : une carte par persona (costume, voix lisible, mission, mode, outils et leur état dans le registre,
  déclencheurs, relais, mesures, rituels) ; jamais l'identifiant brut d'une voix ; à l'interface seulement ;
- GET /personas/<clé> : la fiche et son SKILL.md tel que le dépôt l'a écrit ; aucun chemin libre ;
- POST /personas/<clé> : jeton de session obligatoire, écrit `[personas]` ; le persona coupé n'est plus incarnable,
  son aiguillage (déclencheurs) disparaît, ses rituels aussi, et on ne propose plus de lui passer la main ;
- les rituels « (à venir) » des fiches sont PROPOSÉS comme automatisations d'exemple : source « persona », désactivées,
  rien d'installé, invisibles pour l'outil `automatisations` ; une automatisation sait incarner un persona.
Un persona n'est pas un expert : `[experts]` n'est jamais touché. Aucun service démarré, aucun réseau.
"""

from __future__ import annotations

import asyncio
import http.client
import json
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jarvis_core.automatisation import execution as E
from jarvis_core.automatisation import modele as A
from jarvis_core.automatisation import sources as S
from jarvis_core.cli import valider_fichier
from jarvis_core.modules.famille.personas import persona_tools as PT
from jarvis_core.modules.famille.personas import personas as P
from jarvis_core.modules.famille.personas import personas_fiches as F
from jarvis_core.socle.config import config
from jarvis_core.socle.util import ui_hook
from jarvis_core.surfaces import reglages_http as H
from jarvis_core.surfaces import reglages_lecture as L
from jarvis_core.surfaces.uiproxy import UI_ORIGINS


@pytest.fixture
def serveur(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[int]:
    toml = tmp_path / "jarvis.toml"
    toml.write_text("", encoding="utf-8")
    monkeypatch.setenv("JARVIS_CONFIG", str(toml))
    monkeypatch.setenv("JARVIS_AUTOMATISATIONS_DIR", str(tmp_path / "auto"))
    monkeypatch.setattr(P, "_PERSONAS", tmp_path / "personas.json")  # le registre de l'utilisateur : jamais le vrai
    monkeypatch.setattr(P, "_SESSION_FILE", tmp_path / "session.json")
    monkeypatch.setattr(P, "_state", {"persona": None, "persona_t": 0.0, "speaker": None, "speaker_t": 0.0})
    monkeypatch.setattr(ui_hook, "emit", None)
    monkeypatch.setattr(S, "depuis_routines", lambda: [])
    monkeypatch.setattr(S, "depuis_minuteurs", lambda: [])

    async def faux_systemctl(*argv: str) -> tuple[int, str]:
        return 0, "[]"

    monkeypatch.setattr(S, "lancer_cmd", faux_systemctl)
    L.oublier()
    srv = H.demarrer(0)
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()
    L.oublier()


def appel(
    port: int, methode: str, chemin: str, corps: Any = None, entetes: dict[str, str] | None = None
) -> tuple[int, bytes]:
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}", "Origin": UI_ORIGINS[0], **(entetes or {})}
    brut = None
    if corps is not None:
        brut = json.dumps(corps).encode()
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    return r.status, r.read()


def lire(port: int, chemin: str) -> Any:
    code, brut = appel(port, "GET", chemin)
    assert code == 200, (chemin, code, brut[:200])
    return json.loads(brut)


def jeton() -> dict[str, str]:
    return {"X-Jarvis-Jeton": H.jeton()}


def carte(v: dict[str, Any], cle: str) -> dict[str, Any]:
    return next(p for p in v["personas"] if p["cle"] == cle)


# ── Lecture ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("chemin", ("/personas", "/personas/prof"))
def test_origine_etrangere_refusee(serveur: int, chemin: str) -> None:
    assert appel(serveur, "GET", chemin, entetes={"Origin": "https://exemple.com"})[0] == 403
    assert appel(serveur, "GET", chemin, entetes={"Host": "jarvis.exemple.com"})[0] == 403
    assert appel(serveur, "GET", chemin, entetes={"Sec-Fetch-Site": "cross-site"})[0] == 403


def test_une_carte_par_persona(serveur: int) -> None:
    v = lire(serveur, "/personas")
    fiches = F.charger()
    assert set(fiches) <= {p["cle"] for p in v["personas"]}
    assert "{nom}" in v["entree"]["phrase"] and v["entree"]["retour"] == "Reviens Jarvis" and v["en_scene"] == ""
    prof = carte(v, "prof")
    assert prof["nom"] == fiches["prof"]["name"] and prof["couleur"] == fiches["prof"]["color"]
    assert prof["decor"] == fiches["prof"]["ambiance"] and prof["mission"] == fiches["prof"]["mission"]
    assert prof["mode"] == "court" and prof["mode_libelle"] and prof["actif"] is True and prof["fiche"] is True
    assert prof["declencheurs"] == fiches["prof"]["declencheurs"] and prof["mesure"] == fiches["prof"]["mesure"]
    assert [r["vers"] for r in prof["relais"]] == ["eve"] and prof["relais"][0]["existe"] is True
    assert prof["relais"][0]["vers_nom"] == fiches["eve"]["name"]
    assert [o["nom"] for o in prof["outils"]] == fiches["prof"]["outils"]
    assert all(o["existe"] and o["module"] for o in prof["outils"])  # tous dans le registre
    # actifs, sauf l'outil d'un module coupé par son réglage (connaissances, tant que connaissances.actif est faux)
    assert [o["nom"] for o in prof["outils"] if not o["actif"]] == ["connaissances"]


def test_voix_lisible_jamais_l_identifiant(serveur: int) -> None:
    v = lire(serveur, "/personas")
    brut = json.dumps(v)
    for p in v["personas"]:
        voice_id = P.personas(tous=True)[p["cle"]].get("voice_id")
        if voice_id:
            assert voice_id not in brut
    assert carte(v, "prof")["voix"] == {"nom": P.VOIX_CONNUES[P._V_INGRID], "connue": True}
    P._save(P._PERSONAS, {"voixlibre": {"name": "Voix libre", "style": "x", "voice_id": "IdentifiantInconnu0123"}})
    v = lire(serveur, "/personas")
    assert carte(v, "voixlibre")["voix"] == {"nom": "voix ElevenLabs personnalisée", "connue": False}
    assert "IdentifiantInconnu0123" not in json.dumps(v)
    assert carte(v, "voixlibre")["fiche"] is False  # un persona créé par Jarvis n'a pas de fiche


def test_outil_absent_du_registre_signale(serveur: int, monkeypatch: pytest.MonkeyPatch) -> None:
    fiches = dict(F.charger())
    fiches["prof"] = {**fiches["prof"], "outils": ["quiz", "outil_qui_n_existe_pas"]}
    monkeypatch.setattr(F, "charger", lambda dossier=None: fiches)
    prof = carte(lire(serveur, "/personas"), "prof")
    etat = {o["nom"]: o for o in prof["outils"]}
    assert etat["quiz"]["existe"] is True and etat["outil_qui_n_existe_pas"] == {
        "nom": "outil_qui_n_existe_pas",
        "existe": False,
        "actif": False,
        "module": "",
    }


def test_fiche_detaillee_avec_skill(serveur: int) -> None:
    f = lire(serveur, "/personas/prof")
    assert f["skill"] == (F.DOSSIER / "prof" / "SKILL.md").read_text(encoding="utf-8") and f["skill"]
    for faux in (
        "/personas/inconnu",
        "/personas/../prof",
        "/personas/prof/SKILL.md",
        "/personas/%2e%2e",
        "/personas/PROF",
    ):
        assert appel(serveur, "GET", faux)[0] == 404, faux


# ── Interrupteur ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_basculer_exige_le_jeton_et_ecrit_personas(serveur: int, tmp_path: Path) -> None:
    assert appel(serveur, "POST", "/personas/prof", {"actif": False})[0] == 403
    assert appel(serveur, "POST", "/personas/inconnu", {"actif": False}, jeton())[0] == 404
    assert appel(serveur, "POST", "/personas/prof", {"actif": "non"}, jeton())[0] == 400
    code, brut = appel(serveur, "POST", "/personas/prof", {"actif": False}, jeton())
    assert code == 200 and json.loads(brut)["actif"] is False
    ecrit = tomllib.loads((tmp_path / "jarvis.toml").read_text(encoding="utf-8"))
    assert ecrit["personas"] == {"prof": False} and "experts" not in ecrit  # pas un expert
    assert carte(lire(serveur, "/personas"), "prof")["actif"] is False
    assert appel(serveur, "POST", "/personas/prof", {"actif": True}, jeton())[0] == 200
    assert carte(lire(serveur, "/personas"), "prof")["actif"] is True


def test_persona_coupe_plus_incarnable_et_declencheurs_ignores(serveur: int) -> None:
    assert P.find_persona("prof") == "prof" and "aide aux devoirs" in PT._aiguillage()
    avant = P.bloc_persona(P.personas()["eve"])
    assert P.set_persona("prof") is not None and P.active_persona() is not None
    assert appel(serveur, "POST", "/personas/prof", {"actif": False}, jeton())[0] == 200
    assert P.find_persona("prof") is None and "prof" not in P.personas() and P.active_persona() is None
    assert "aide aux devoirs" not in PT._aiguillage() and "eve ←" in PT._aiguillage()
    assert "prof" in P.personas(tous=True)  # la page, elle, le voit encore
    # Un persona qui proposait de lui passer la main ne le propose plus (Ève : le français), et le retrouve ensuite.
    assert "pour le français" in avant and "pour le français" not in P.bloc_persona(P.personas()["eve"])
    assert appel(serveur, "POST", "/personas/eve", {"actif": False}, jeton())[0] == 200
    assert appel(serveur, "POST", "/personas/eve", {"actif": True}, jeton())[0] == 200
    assert appel(serveur, "POST", "/personas/prof", {"actif": True}, jeton())[0] == 200
    assert P.find_persona("prof") == "prof" and P.bloc_persona(P.personas()["eve"]) == avant


def test_relais_vers_un_persona_coupe_retire(serveur: int) -> None:
    prof = P.personas()["prof"]
    assert "pour revoir une notion fragile" in P.bloc_persona(prof)
    assert appel(serveur, "POST", "/personas/eve", {"actif": False}, jeton())[0] == 200
    assert "pour revoir une notion fragile" not in P.bloc_persona(P.personas()["prof"])
    assert "passer la main" not in P.bloc_persona(P.personas()["prof"])


def test_valider_personas_dans_jarvis_toml(tmp_path: Path) -> None:
    p = tmp_path / "j.toml"
    p.write_text('[personas]\nprof = false\ninconnu = true\neve = "oui"\n', encoding="utf-8")
    erreurs = valider_fichier(p)
    assert any("personas.inconnu" in e for e in erreurs) and any("personas.eve" in e for e in erreurs)
    assert not any("personas.prof" in e for e in erreurs)


# ── Rituels proposés ─────────────────────────────────────────────────────────────────────────────────────────────────
def a_venir() -> list[tuple[str, str]]:
    return [(c, r) for c, f in F.charger().items() for r in f["rituels"] if isinstance(r, str) and "(à venir" in r]


def test_rituels_proposes_desactives(serveur: int, tmp_path: Path) -> None:
    attendus = a_venir()
    assert attendus
    brut_fiches = {c: json.dumps(f["rituels"], ensure_ascii=False) for c, f in F.charger().items()}
    liste = lire(serveur, "/automatisations")["liste"]
    propo = [x for x in liste if x["source"] == "persona"]
    assert len(propo) == len(attendus) and all(x["proposee"] and x["actif"] is False for x in propo)
    assert all(x["destination"] == "voix" and x["prochaine"] is None and x["persona"] for x in propo)
    assert {x["persona"] for x in propo} == {c for c, _ in attendus}
    assert all("à venir" not in x["action"] for x in propo)
    # Rien d'installé ni de modifié : ni fichier d'automatisations, ni texte de fiche, ni outil.
    assert not (tmp_path / "auto" / "automatisations.json").exists()
    assert A.charger() == {} and all("persona" not in a.id for a in asyncio.run(S.toutes()))
    assert {c: json.dumps(f["rituels"], ensure_ascii=False) for c, f in F.charger().items()} == brut_fiches
    ids = [x["id"] for x in propo]
    assert len(set(ids)) == len(ids)


def test_rituel_marque_dans_la_carte(serveur: int) -> None:
    v = lire(serveur, "/personas")
    for cle, brut in a_venir():
        r = next(x for x in carte(v, cle)["rituels"] if x["texte"] == brut)
        assert r["a_venir"] is True and r["propose"] is True
    assert appel(serveur, "POST", "/personas/conteur", {"actif": False}, jeton())[0] == 200
    assert not any(
        x["persona"] == "conteur" for x in lire(serveur, "/automatisations")["liste"]
    )  # coupé : plus proposé


def test_automatisation_en_persona(serveur: int, monkeypatch: pytest.MonkeyPatch) -> None:
    a = A.Automatisation(
        id="a-essai",
        declencheur="cron:0 17 * * 1-5",
        action=A.Action(A.PHRASE, texte="Demande les devoirs du jour", persona="prof"),
        destination=A.VOIX,
    )
    A.valider(a)  # un persona connu et actif
    assert "persona prof" in a.action.resume()
    assert A.Automatisation.depuis(a.en_dict()).action.persona == "prof"
    consigne = E.consigne(a)
    assert P.bloc_persona(P.personas()["prof"]) in consigne and "Demande les devoirs du jour" in consigne
    for faux, motif in (
        (A.Action(A.PHRASE, texte="x", persona="inconnu"), "inconnu"),
        (A.Action(A.PHRASE, texte="x", persona="prof", expert="dev"), "pas les deux"),
    ):
        with pytest.raises(A.AutomatisationInvalide, match=motif):
            A.valider(A.Automatisation(id="b", declencheur="cron:0 7 * * *", action=faux))
    # Coupé : refusée à la validation et à l'exécution (la mission n'est jamais lancée).
    assert appel(serveur, "POST", "/personas/prof", {"actif": False}, jeton())[0] == 200
    with pytest.raises(A.AutomatisationInvalide, match="coupé"):
        A.valider(a)
    from jarvis_core.brain import missions

    async def pas_de_mission() -> None:
        raise AssertionError("aucune mission pour un persona coupé")

    monkeypatch.setattr(missions, "pret", pas_de_mission)
    assert asyncio.run(E._faire_phrase(a))[0] == A.REFUSEE


def test_personas_hors_experts(serveur: int) -> None:
    experts = {e["id"] for e in lire(serveur, "/experts")["experts"]}
    assert experts.isdisjoint(p["cle"] for p in lire(serveur, "/personas")["personas"])
    assert config.personas_ecrits() == {} and config.experts_ecrits() == {}
