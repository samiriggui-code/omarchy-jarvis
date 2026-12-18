"""Avatars des personas : servis seulement pour une clé du registre, jamais par un chemin libre."""

from __future__ import annotations

from jarvis_core.surfaces import reglages_http, reglages_personas


def test_avatar_d_un_persona_connu() -> None:
    image = reglages_personas.avatar_de("/personas/prof/avatar.png")
    assert isinstance(image, bytes) and image[:8] == b"\x89PNG\r\n\x1a\n"


def test_chemin_qui_n_est_pas_un_avatar() -> None:
    assert reglages_personas.avatar_de("/personas/prof") is False
    assert reglages_personas.avatar_de("/personas/../../etc/passwd/avatar.png") is False


def test_persona_inconnu_sans_avatar() -> None:
    assert reglages_personas.avatar_de("/personas/inconnu-zz/avatar.png") is None


def test_les_fiches_annoncent_leur_avatar() -> None:
    vue = reglages_personas.personas()
    avec = {p["cle"] for p in vue["personas"] if p.get("avatar")}
    assert {"prof", "eve", "mathematicien", "friday", "kabyle"} <= avec


def test_lecture_permise_a_un_appareil() -> None:
    assert reglages_http.lecture_appareil("/personas/prof/avatar.png")


def test_avatar_de_jarvis_present_et_lisible_par_un_appareil() -> None:
    from jarvis_core.modules.famille.personas.personas_fiches import DOSSIER

    assert (DOSSIER.parent / "jarvis" / "avatar.png").is_file()
    assert reglages_http.lecture_appareil("/jarvis/avatar.png")
