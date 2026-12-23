"""La scène du HUD (17/11) : l'état tenu par le Core (clé stable, origine, rejeu à la reconnexion), les réglages et l'outil `scene`."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest

from jarvis_core.modules.corps.scene import scene_tools
from jarvis_core.socle.registre import modules
from jarvis_core.socle.util import scene, ui_hook


@pytest.fixture(autouse=True)
def _scene_propre(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    scene.oublier()
    ui_hook.etat_interface = {}
    envoyes: list[dict[str, Any]] = []
    monkeypatch.setattr(ui_hook, "emit", envoyes.append)
    for nom in (
        "JARVIS_SCENE",
        "JARVIS_SCENE_COULEURS",
        "JARVIS_SCENE_ECART",
        "JARVIS_SCENE_MAX",
        "JARVIS_SCENE_REPLI_S",
    ):
        monkeypatch.delenv(nom, raising=False)
    monkeypatch.setattr("jarvis_core.socle.util._proc._child", lambda: False)
    monkeypatch.setattr(scene_tools, "_child", lambda: False)
    yield envoyes
    scene.oublier()
    ui_hook.etat_interface = {}


def _appel(**a: Any) -> dict[str, Any]:
    async def appeler() -> dict[str, Any]:
        return await scene_tools.scene_tool.handler(a)

    return asyncio.run(appeler())


def _texte(r: dict[str, Any]) -> str:
    return str(r["content"][0]["text"])


def _hud(*fenetres: dict[str, Any], reserve: tuple[dict[str, Any], ...] = ()) -> None:
    ui_hook.maj_etat({"fenetres": list(fenetres), "reserve": list(reserve), "scene": True, "page_s": 60})


# ── l'état côté Core ─────────────────────────────────────────────────────────────────────────────────────────────────


def test_une_fenetre_recoit_sa_cle_son_origine_et_sa_date(_scene_propre: list[dict[str, Any]]) -> None:
    ui_hook.show("youtube", title="Les volcans", id="abc")
    msg = _scene_propre[-1]
    assert msg["scene_cle"] == "youtube:abc" and msg["origine"]["genre"] == "jarvis" and msg["date"] > 0


def test_le_persona_en_scene_est_l_origine_des_fenetres(_scene_propre: list[dict[str, Any]]) -> None:
    ui_hook.show("ambiance", persona="Charles", persona_cle="prof", color="#ff6fb5")
    ui_hook.show("quiz", questions=[])
    assert _scene_propre[-1]["origine"] == {"genre": "persona", "nom": "Charles", "cle": "prof", "couleur": "#ff6fb5"}
    ui_hook.show("ambiance", persona="", query="")
    ui_hook.show("quiz", questions=[])
    assert _scene_propre[-1]["origine"]["genre"] == "jarvis"


def test_le_meme_contenu_garde_la_meme_cle_et_ne_s_ajoute_pas() -> None:
    panneaux = [{"type": "chart", "title": "Ventes"}]
    ui_hook.show("display", title="a", panels=panneaux)
    ui_hook.show("display", title="b", panels=panneaux)
    ui_hook.show("display", title="c", panels=[{"type": "text", "title": "Autre"}])
    assert len(scene.rejouer()) == 2


def test_ce_qui_ne_se_rejoue_pas_n_est_pas_retenu() -> None:
    for kind in ("password_prompt", "camera_snap", "face", "workflow", "terminal", "ui_layout", "scene_cmd"):
        ui_hook.show(kind, id="x")
    assert scene.rejouer() == []


def test_le_rejeu_redonne_les_fenetres_marquees(_scene_propre: list[dict[str, Any]]) -> None:
    ui_hook.show("youtube", title="Les volcans", id="abc")
    ui_hook.show("quiz", questions=[{"question": "?"}])
    rejeu = scene.rejouer()
    assert [m["kind"] for m in rejeu] == ["youtube", "quiz"] and all(m["t"] == "media" and m["rejeu"] for m in rejeu)


def test_une_fenetre_fermee_dans_le_hud_n_est_plus_rejouee() -> None:
    ui_hook.show("youtube", id="abc")
    ui_hook.show("quiz", questions=[])
    _hud(
        {"id": "md-youtube", "cle": "youtube:abc#0"}, {"id": "quiz-3", "cle": "quiz#0"}
    )  # le HUD les montre : « vues »
    _hud({"id": "quiz-3", "cle": "quiz#0"})  # la vidéo est fermée
    assert [m["kind"] for m in scene.rejouer()] == ["quiz"]


def test_une_page_fraiche_ne_fait_rien_oublier() -> None:
    ui_hook.show("quiz", questions=[])
    _hud({"id": "quiz-3", "cle": "quiz#0"})
    ui_hook.maj_etat({"fenetres": [], "reserve": [], "page_s": 0.4})  # rechargée : pas encore de rejeu
    assert len(scene.rejouer()) == 1


def test_la_reserve_compte_comme_presente() -> None:
    ui_hook.show("quiz", questions=[])
    _hud({"id": "quiz-3", "cle": "quiz#0"})
    _hud(reserve=({"id": "quiz-3", "cle": "quiz#0", "etat": "repliee"},))
    assert len(scene.rejouer()) == 1


def test_scene_coupee_rien_n_est_retenu(monkeypatch: pytest.MonkeyPatch, _scene_propre: list[dict[str, Any]]) -> None:
    monkeypatch.setenv("JARVIS_SCENE", "0")
    ui_hook.show("quiz", questions=[])
    assert scene.rejouer() == [] and "scene_cle" not in _scene_propre[-1]


# ── les réglages ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_reglages_par_defaut_et_valeurs_hors_bornes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert scene.reglages() == {"actif": True, "couleurs": "hud", "ecart": "lisible", "max": 6, "repli_s": 30,
                                "orbe": "nouvelle"}
    monkeypatch.setenv("JARVIS_SCENE_COULEURS", "hyprland")
    monkeypatch.setenv("JARVIS_SCENE_ECART", "aucun")
    monkeypatch.setenv("JARVIS_SCENE_MAX", "99")
    monkeypatch.setenv("JARVIS_ORBE", "ancienne")
    assert scene.reglages() == {"actif": True, "couleurs": "hyprland", "ecart": "aucun", "max": 12, "repli_s": 30,
                                "orbe": "ancienne"}


def test_le_module_est_allume_par_defaut_et_coupe_avec_le_reglage(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "scene" not in modules.coupes()
    monkeypatch.setenv("JARVIS_SCENE", "0")
    assert "scene" in modules.coupes()


def test_l_ancien_affichage_reste_disponible_par_le_reglage() -> None:
    """La condition de l'allumage par défaut : le réglage existe, se coupe, et ne touche pas aux outils d'affichage."""
    from jarvis_core.socle.config import config

    r = config.reglage("interface.scene")
    assert r is not None and r.defaut is True and not r.verrou
    assert "affichage" not in {o for o in modules.outils_coupes()}


# ── l'outil ──────────────────────────────────────────────────────────────────────────────────────────────────────────


def test_lister_montre_ecran_et_reserve() -> None:
    _hud(
        {"id": "quiz-3", "type": "quiz", "etat": "active", "origine": {"genre": "persona", "nom": "Charles"}},
        reserve=({"id": "dp-0-video-Volcan", "type": "video", "etat": "repliee"},),
    )
    d = json.loads(_texte(_appel(action="lister")))
    assert (
        d["mode"] == "tuiles"
        and [f["id"] for f in d["fenetres"]] == ["quiz-3"]
        and d["reserve"][0]["id"] == "dp-0-video-Volcan"
    )


@pytest.mark.parametrize("action", ["montrer", "replier", "fermer", "agrandir", "reduire"])
def test_les_actions_simples_envoient_la_commande(action: str, _scene_propre: list[dict[str, Any]]) -> None:
    _hud({"id": "quiz-3"}, reserve=({"id": "res-1"},))
    r = _appel(action=action, id="res-1")
    assert not r.get("is_error")
    cmd = _scene_propre[-1]
    assert cmd["kind"] == "scene_cmd" and cmd["op"] == action and cmd["id"] == "res-1"


def test_placer_demande_une_zone_valide(_scene_propre: list[dict[str, Any]]) -> None:
    _hud({"id": "quiz-3"})
    assert _appel(action="placer", id="quiz-3", zone="dessous").get("is_error")
    assert _appel(action="placer", id="quiz-3").get("is_error")
    r = _appel(action="placer", id="quiz-3", zone="gauche")
    assert not r.get("is_error") and _scene_propre[-1]["zone"] == "gauche"


def test_grouper_epingler_flotter_etat(_scene_propre: list[dict[str, Any]]) -> None:
    _hud({"id": "a"}, {"id": "b"})
    assert _appel(action="grouper", ids=["a"]).get("is_error")
    assert not _appel(action="grouper", ids=["a", "b"], nom="Leçon").get("is_error")
    assert _scene_propre[-1]["ids"] == ["a", "b"] and _scene_propre[-1]["nom"] == "Leçon"
    _appel(action="epingler", id="a")
    assert _scene_propre[-1]["valeur"] is True
    _appel(action="flotter", id="a", valeur="false")
    assert _scene_propre[-1]["valeur"] is False
    assert _appel(action="etat", id="a", valeur="n'importe").get("is_error")
    assert not _appel(action="etat", id="a", valeur="finie").get("is_error")


def test_une_fenetre_inconnue_est_refusee(_scene_propre: list[dict[str, Any]]) -> None:
    _hud({"id": "a"})
    r = _appel(action="fermer", id="fantome")
    assert (
        r.get("is_error")
        and "scene lister" in _texte(r)
        and not any(m.get("kind") == "scene_cmd" for m in _scene_propre)
    )


def test_un_enfant_ne_range_rien(monkeypatch: pytest.MonkeyPatch, _scene_propre: list[dict[str, Any]]) -> None:
    _hud({"id": "a"})
    monkeypatch.setattr(scene_tools, "_child", lambda: True)
    assert _appel(action="fermer", id="a").get("is_error")
    assert not _appel(action="lister").get("is_error")


def test_le_navigateur_exige_la_demande_de_l_interlocuteur(monkeypatch: pytest.MonkeyPatch) -> None:
    from jarvis_core.brain import omarchy_tools
    from jarvis_core.socle.util import workspaces

    actions: list[Any] = []

    async def allouer(roles: list[str]) -> dict[str, Any]:
        return {"bureaux": {roles[0]: 4}, "fermees": 0, "detail": []}

    async def hypr(cmd: str) -> str:
        actions.append(cmd)
        return ""

    monkeypatch.setattr(workspaces, "allocate", allouer)
    monkeypatch.setattr(workspaces, "_hypr", hypr)
    monkeypatch.setattr(omarchy_tools, "_spawn", lambda *args, **kw: actions.append(args))
    refus = _appel(action="navigateur", url="https://exemple.org")
    assert refus.get("is_error") and actions == []
    mauvaise = _appel(action="navigateur", url="file:///etc/passwd", demande_par_interlocuteur=True)
    assert mauvaise.get("is_error") and actions == []
    ok = _appel(action="navigateur", url="https://exemple.org", demande_par_interlocuteur=True)
    assert (
        not ok.get("is_error")
        and "bureau 4" in _texte(ok)
        and ("omarchy", "launch", "browser", "https://exemple.org") in actions
    )


def test_la_description_dit_que_tout_s_affiche_dans_le_hud() -> None:
    assert "AUTRE bureau" in scene_tools.DESCRIPTION and "demande_par_interlocuteur" in scene_tools.DESCRIPTION


# ── le pont ──────────────────────────────────────────────────────────────────────────────────────────────────────────


class _Ws:
    def __init__(self) -> None:
        self.recus: list[dict[str, Any]] = []

    async def send(self, data: str) -> None:
        self.recus.append(json.loads(data))


def test_le_pont_rejoue_la_scene_au_pc_seulement() -> None:
    from jarvis_core.surfaces.bridge import OrbBridge

    ui_hook.show("quiz", questions=[])
    pont = OrbBridge(on_command=lambda c: asyncio.sleep(0))
    pc, tablette = _Ws(), _Ws()
    pont._ecran[pc], pont._ecran[tablette] = "", "tab1"
    asyncio.run(pont._scene_accueil(pc))
    asyncio.run(pont._scene_accueil(tablette))
    assert [m["kind"] for m in pc.recus] == ["scene_reglages", "quiz"] and pc.recus[1]["rejeu"] is True
    assert [m["kind"] for m in tablette.recus] == ["scene_reglages"]
