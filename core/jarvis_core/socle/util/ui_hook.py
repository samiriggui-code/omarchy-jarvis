"""Relais outils → interface plein écran.

Un outil qui veut ouvrir quelque chose DANS l'interface (lecteur YouTube,
épisode Plex, carte des vols) appelle ``show(...)`` ; l'agent de bureau branche
``emit`` sur le pont de l'orbe au démarrage. Sans interface : sans effet.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

emit: Callable[[dict[str, Any]], None] | None = None
# Branché par l'agent de bureau : Jarvis prend la parole de lui-même (fin d'un travail long).
announce: Callable[[str], Awaitable[None]] | None = None
# Réplique préenregistrée (cache vocal, par événement) jouée tout de suite : commentaire en direct, sans latence.
cue: Callable[..., Any] | None = None
# Dire une courte phrase tout de suite, même au milieu d'un travail (ex. chaque objet d'un scan).
say: Callable[[str], Awaitable[None]] | None = None
# Donner une consigne interne au cerveau quand il est libre (ex. : présenter un projet terminé).
prompt: Callable[[str], Any] | None = None
# Jarvis est-il occupé (il parle, réfléchit ou écoute) ? Pour enchaîner seulement quand il a fini.
busy: Callable[[], bool] | None = None
# Jarvis joue-t-il un son en ce moment (voix, réplique) ?
playing: Callable[[], bool] | None = None
# « Mets-toi en veille » : plus d'écoute de suite, le mot de réveil seul (desktop/agent.py).
standby: Callable[[], None] | None = None
# Appel en cours (WhatsApp) : plus d'écoute de suite, seulement « Hey Jarvis » ; puis retour à la normale.
call_mode: Callable[[bool], None] | None = None
# États lus par le crochet des routines (brain/routines.py) : une routine programmée ne part pas pendant un appel, la
# veille ou un brief. À brancher par l'agent de bureau ; non branchés (None) = inconnus, la routine n'attend pas pour eux.
en_appel: Callable[[], bool] | None = None
en_veille: Callable[[], bool] | None = None
en_brief: Callable[[], bool] | None = None


_PERSON_KINDS = {"camera_snap", "face", "face_enroll", "camera_live"}
# Scènes dont le TEXTE vient du Core (capacités, états, libellés) : traduit en anglais pour Friday. Jamais les contenus de
# l'utilisateur (mails, agenda, titres Plex / YouTube, noms de dépôts) ni ce que le cerveau écrit déjà dans sa langue (display).
_TRANSLATE_KINDS = {"capabilities", "tableau_socle", "tableau_suite", "self", "self_overview", "home_overview", "weather", "vps_health", "vps", "camera_live", "camera_snap",
                    "face", "face_enroll", "social", "project_recap", "launch_board", "workflow", "notice", "network", "ichivol",
                    "deploy", "documentary", "revision", "quiz", "project", "project_brief", "terminal"}
# Appelé par l'agent : exécute `fn` sur la boucle de Jarvis, depuis n'importe quel thread.
call_soon: Callable[[Callable[[], None]], Any] | None = None
warm_translations: Callable[[], None] | None = None


def show(kind: str, **data: Any) -> bool:
    if emit is None:
        return False
    from jarvis_core.socle.securite.privacy import camera_masked, scrub_data

    from jarvis_core.socle.langue.lang import english

    if english() and kind in _TRANSLATE_KINDS:
        try:
            from jarvis_core.socle.langue import i18n_core

            raw = dict(data)
            data = i18n_core.translate_data(data, (lambda: call_soon(lambda: show(kind, **raw))) if call_soon else None)
        except Exception:  # noqa: BLE001 — jamais bloquer l'affichage pour une traduction
            pass
    if kind in _PERSON_KINDS and camera_masked():
        # Brief ou tournage : AUCUNE image d'une personne (lui, ses filles…) n'est affichée ; le reste de la scène demeure.
        data = {k: v for k, v in data.items() if k != "shot"}
        data["private"] = True
    from jarvis_core.socle.util import scene

    data = scene.annoter(kind, scrub_data(data))   # clé stable, origine, contenu retenu pour une reconnexion (scène du HUD)
    emit({"t": "media", "kind": kind, **data})   # IP, MAC, clés masquées ; proches masqués en brief
    return True


# ── État RÉEL de l'interface, tenu par la page elle-même (JarvisHolo → overlay « etat: » → agent « uistate ») ──────────
# Pas déduit des appels d'outils : une fenêtre fermée, effacée ou plantée disparaît d'ici, et la disparition est notée.
import time as _time

etat_interface: dict[str, Any] = {}          # {"fenetres": [...], "rangees": [...], "titre", "saisie", "recu": t}
fermetures: list[dict[str, Any]] = []        # fenêtres disparues : {"id", "titre", "type", "quand"} (10 dernières)
interface_visible: bool | None = None        # l'interface plein écran est-elle affichée ?


def maj_etat(etat: dict[str, Any]) -> list[dict[str, Any]]:
    """Nouvel état envoyé par la page. → fenêtres qui viennent de disparaître."""
    global etat_interface
    avant = {f.get("id"): f for f in etat_interface.get("fenetres") or []}
    apres = {f.get("id") for f in etat.get("fenetres") or []}
    # Repliée dans la barre du bas n'est pas disparue (13/12 : le repli est automatique quand la place manque).
    repliees = {i for g in etat.get("rangees") or [] for i in g.get("ids") or []}
    parties = [dict(f, quand=_time.time()) for i, f in avant.items() if i not in apres and i not in repliees]
    fermetures.extend(parties)
    del fermetures[:-10]
    etat_interface = {**etat, "recu": _time.time()}
    from jarvis_core.socle.util import scene

    scene.maj_etat(etat)
    return parties


def fenetres_media() -> list[dict[str, Any]]:
    """Les fenêtres de lecture (vidéo, son) réellement présentes à l'écran."""
    return [f for f in etat_interface.get("fenetres") or [] if f.get("lecture") is not None or
            f.get("type") in ("youtube", "plex", "video", "player", "audio", "camera", "streaming")]
