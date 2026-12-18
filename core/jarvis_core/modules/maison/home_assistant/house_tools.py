"""Outils maison exposés à l'agent : Home Assistant et Plex.

Passent par les adaptateurs existants (``homeassistant.py``, ``plex.py``) :
mêmes garde-fous (domaines pilotables, ambiguïtés refusées), aucun accès
HTTP libre. Sans ``JARVIS_HASS_TOKEN`` chaque outil le dit simplement.
"""
from __future__ import annotations

import asyncio
import json
from urllib import parse
import logging
from typing import Any

from claude_agent_sdk import tool

from jarvis_core.modules.maison.home_assistant.homeassistant import (
    CONTROLLABLE,
    _action_of,
    _fold,
    _streaming_app_of,
    HomeAssistantAdapter,
    HomeAssistantAmbiguous,
    HomeAssistantUnavailable,
)
from jarvis_core.modules.maison.cinema.plex import PLAYERS, PlexAdapter, PlexAmbiguous, PlexUnavailable

logger = logging.getLogger("jarvis.brain.house")

_hass: HomeAssistantAdapter | None = None
_plex: PlexAdapter | None = None


def _ha() -> HomeAssistantAdapter:
    global _hass
    if _hass is None:
        _hass = HomeAssistantAdapter()
    return _hass


def _px() -> PlexAdapter:
    global _plex
    if _plex is None:
        _plex = PlexAdapter()
    return _plex


def _text(msg: str, *, error: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {"content": [{"type": "text", "text": msg}]}
    if error:
        out["is_error"] = True
    return out


def _json(data: Any) -> dict[str, Any]:
    return _text(json.dumps(data, ensure_ascii=False, default=str)[:6000])


_FAILURES = (HomeAssistantUnavailable, HomeAssistantAmbiguous, PlexUnavailable, PlexAmbiguous)

# Domaines CRITIQUES (§5.3) : accès physique et scénarios libres. Lumières, prises, ventilateurs, climat, médias et
# scènes restent des actions sans accord, comme avant. Les autres passent par socle/securite/critique.py : visage du
# propriétaire reconnu à la caméra, puis son accord vocal ; jamais depuis une session distante.
CRITIQUES = frozenset({"cover", "lock", "alarm_control_panel", "script"})


def _garde(kind: str, entites: list[str], *params: object, what: str) -> str | None:
    """None = l'action peut partir ; sinon le refus à rendre (rien n'est envoyé à Home Assistant)."""
    if not any(e.split(".", 1)[0] in CRITIQUES for e in entites):
        return None
    from jarvis_core.socle.securite import critique

    return critique.exiger(kind, *sorted(entites), *params, what=what)


@tool(
    "house_devices",
    "Liste les appareils de la maison connus de Home Assistant (TV, Apple TV, "
    "Freebox, machine à laver, lumières, capteurs…) avec leur état. "
    "`query` filtre par nom, pièce ou identifiant (vide = tout).",
    {"type": "object", "properties": {"query": {"type": "string"}}, "additionalProperties": False},
)
async def house_devices(a: dict[str, Any]) -> dict[str, Any]:
    try:
        entities = await _ha().inventory()
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    q = str(a.get("query") or "").strip().lower()
    rows = [
        {"id": e.entity_id, "nom": e.name, "état": e.state, "pièce": e.area}
        for e in entities
        if not q or q in f"{e.entity_id} {e.name} {e.area or ''}".lower()
    ]
    return _json({"total": len(rows), "appareils": rows[:80]})


@tool(
    "house_command",
    "Commande domestique en langage naturel, résolue sans ambiguïté par Home "
    "Assistant : « allume la télé de la chambre », « pause sur l'Apple TV », "
    "« lance Netflix sur la Freebox ». Préfère cet outil ; refuse si plusieurs "
    "appareils correspondent. Portail, porte de garage, volets, serrure, alarme, script : action critique (visage du "
    "propriétaire puis son accord ; le 1er appel dit quoi faire, rappelle avec la même phrase).",
    {"phrase": str},
)
async def house_command(a: dict[str, Any]) -> dict[str, Any]:
    phrase = str(a.get("phrase") or "").strip()
    try:
        ha = _ha()
        # Une plateforme nommée (Netflix, YouTube…) prend le chemin streaming.
        if _streaming_app_of(_fold(phrase)):
            result = await ha.execute_streaming(phrase)
        else:
            if _action_of(_fold(phrase)) is not None:      # un ordre (pas une question d'état) : porte, serrure, alarme ?
                cibles = [e.entity_id for e in await ha.resolve(phrase)]
                if refus := _garde("house_command", cibles, _fold(phrase),
                                   what=f"« {phrase[:120]} » ({', '.join(cibles[:3])})"):
                    return _text(refus)
            result = await ha.execute(phrase)
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    logger.info("maison · « %s » → %s", phrase[:60], str(result)[:120])
    if isinstance(result, dict) and result.get("ok") and result.get("action") == "streaming":
        # Une appli de streaming envoyée sur une télé : on ne la dit ouverte qu'une fois VUE au premier plan.
        from jarvis_core.modules.maison.cinema import tv_verif
        from jarvis_core.modules.maison.cinema.tv_tools import APPS, _tvs

        room = next((r for r, tv in _tvs().items() if result.get("entity_id") in (tv.get("player"), tv.get("remote"))), "")
        app = APPS.get(str(result.get("app") or ""))
        if room and app:
            statut, raison = await tv_verif.verifier(room, "app", app[0], applis=(app[1], app[2], app[0]),
                                                     relance={"outil": "tv_app", "args": {"app": app[0], "room": room}})
            if statut != "confirme":
                return _text(f"NON CONFIRMÉ : l'ordre d'ouvrir {app[0]} est parti vers la télé du {room}, mais {raison}. "
                             "Dis-le tel quel.", error=True)
            result = {**result, "confirme": True}
    return _json(result)


@tool(
    "house_service",
    "Appel direct d'un service Home Assistant sur une entité précise (id vu "
    "avec house_devices), pour ce que house_command ne sait pas formuler : "
    "volume_set, select_source, set_temperature… Domaines autorisés : "
    + ", ".join(sorted(CONTROLLABLE)) + ". cover (portail, garage, volets), lock, alarm_control_panel et script sont "
    "critiques : le Core exige le visage du propriétaire puis son accord (le 1er appel dit quoi faire).",
    {
        "type": "object",
        "properties": {
            "entity_id": {"type": "string"},
            "service": {"type": "string", "description": "ex. turn_on, media_pause, volume_set"},
            "data": {"type": "object", "description": "paramètres en plus de entity_id"},
        },
        "required": ["entity_id", "service"],
        "additionalProperties": False,
    },
)
async def house_service(a: dict[str, Any]) -> dict[str, Any]:
    entity_id = str(a["entity_id"]).strip()
    domain = entity_id.split(".", 1)[0]
    payload = {**(a.get("data") or {}), "entity_id": entity_id}
    service = str(a["service"]).strip()
    if refus := _garde("house_service", [entity_id], service, json.dumps(a.get("data") or {}, sort_keys=True, default=str),
                       what=f"{domain}.{service} sur {entity_id}"):
        return _text(refus)
    try:
        await _ha()._post_service(domain, str(a["service"]).strip(), payload)
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    logger.info("maison · %s.%s %s", domain, a["service"], entity_id)
    return _text(f"{domain}.{a['service']} envoyé à {entity_id}")


@tool(
    "plex_play",
    "Lance un film ou une série de la bibliothèque Plex sur une TV, ou sur l'écran du PC "
    "dans l'interface JARVIS (room « interface » : petite fenêtre de lecture). Un titre de film "
    "lance le film (même si une série du même nom est entamée) ; une série reprend à l'épisode "
    "en cours ; pour un épisode précis, dis « saison N épisode M ». `room` : " + ", ".join(sorted(PLAYERS)) + ", interface.",
    {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "room": {"type": "string", "enum": [*sorted(PLAYERS), "interface"]},
        },
        "required": ["title"],
        "additionalProperties": False,
    },
)
async def plex_play(a: dict[str, Any]) -> dict[str, Any]:
    if a.get("room") == "interface":
        from jarvis_core.socle.util import ui_hook

        try:
            targets = await _px().resolve(str(a["title"]))
        except _FAILURES as exc:
            return _text(str(exc), error=True)
        if not targets:
            return _text("aucun titre ne correspond", error=True)
        it = targets[0]
        if not ui_hook.show("plex", key=it.rating_key, title=it.label, resume_ms=it.offset_ms):
            return _text("l'interface JARVIS n'est pas affichée", error=True)
        return _json({"ok": True, "lecture": it.label, "sur": "interface"})
    from jarvis_core.modules.maison.cinema.plex import DEFAULT_ROOM, _fold as _pfold, _room_of
    from jarvis_core.modules.maison.cinema import tv_verif

    room = a.get("room") or _room_of(_pfold(str(a["title"]))) or DEFAULT_ROOM
    await _reveiller(room)                       # box en veille : on la réveille AVANT d'envoyer le film
    try:
        result = await _px().execute(str(a["title"]), room=room)
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    logger.info("plex · « %s » → %s", a["title"], str(result)[:120])
    if not (result.get("ok") and result.get("action") == "play"):
        return _json(result)
    # L'ordre est parti : on ne dit « c'est lancé » qu'une fois la lecture VUE (session Plex qui avance, bonne appli).
    kind = PLAYERS[room].kind if room in PLAYERS else ""
    relance = {"outil": "plex_play", "args": {"title": a["title"], "room": room}}
    if kind == "infuse":
        # Chambre : Infuse lit le fichier, Plex ne voit rien — la preuve vient de l'Apple TV (Infuse, bon titre, lecture).
        reperes = [result.get("show") or result.get("title") or ""]
        if result.get("season") and result.get("episode"):
            reperes += [f"s{result['season']}", f"e{result['episode']}"]
        statut, raison = await tv_verif.verifier(room, "infuse", str(result.get("title") or a["title"]), cle="|".join(reperes),
                                                 applis=("Infuse",), relance=relance)
    else:
        applis = {"cast": ("com.google.android.apps.mediashell",), "appletv": ("plex",),
                  "android_ui": ("com.plexapp.android",)}.get(kind, ())
        statut, raison = await tv_verif.verifier(room, "plex", str(result.get("title") or a["title"]), cle=str(result.get("rating_key") or ""),
                                                 applis=applis, relance=relance)
    if statut != "confirme":
        return _text(f"NON CONFIRMÉ : j'ai envoyé « {result.get('title')} » sur la télé du {room}, mais {raison}. "
                     "Dis-le tel quel, sans prétendre que ça joue.", error=True)
    return _json({**{k: v for k, v in result.items() if k != "rating_key"}, "confirme": True, "preuve": raison})


async def _reveiller(room: str) -> None:
    """Télé en veille ou éteinte : on l'allume et on lui laisse le temps de se réveiller (la vérification suit)."""
    from jarvis_core.modules.maison.cinema import tv_verif

    tv = tv_verif._tele(room)
    remote = tv.get("remote")
    if not remote:
        return
    try:
        st = await asyncio.to_thread(tv_verif._ha_get, remote)
        if str(st.get("state")) in ("off", "standby"):
            await _ha()._post_service("remote", "turn_on", {"entity_id": remote})
            logger.info("plex · télé du %s réveillée", room)
            await asyncio.sleep(4)
    except Exception as exc:  # noqa: BLE001 — la vérification dira si la télé est restée éteinte
        logger.info("plex · réveil de la télé du %s : %s", room, type(exc).__name__)


@tool(
    "plex_search",
    "Cherche dans la bibliothèque Plex (films, séries, épisodes en cours) sans rien lancer.",
    {"query": str},
)
async def plex_search(a: dict[str, Any]) -> dict[str, Any]:
    try:
        items = await _px().search(str(a.get("query") or ""))
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    # key : l'interface en tire l'affiche (relais local, le jeton reste côté Core).
    return _json([{"label": i.label, "key": i.rating_key, "kind": i.kind} for i in items[:20]])


@tool(
    "plex_library",
    "Ouvre dans l'interface JARVIS la bibliothèque Plex en affiches : `kind` films (fenêtre "
    "Cinéma) ou series (fenêtre Séries). `sort` : recent (derniers ajouts, défaut), alpha, annee. "
    "Pour « qu'est-ce qu'il y a comme films », « montre-moi mes séries ».",
    {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["films", "series"]},
            "sort": {"type": "string", "enum": ["recent", "alpha", "annee"]},
        },
        "required": ["kind"],
        "additionalProperties": False,
    },
)
async def plex_library(a: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    px, kind = _px(), a["kind"]
    want = "movie" if kind == "films" else "show"
    order = {"recent": "addedAt:desc", "alpha": "titleSort", "annee": "year:desc"}[a.get("sort") or "recent"]
    try:
        sections = (await px._fetch("/library/sections")).get("Directory", [])
        sec = next((d for d in sections if d.get("type") == want), None)
        if sec is None:
            return _text(f"aucune bibliothèque de {kind}", error=True)
        raw = (await px._fetch(f"/library/sections/{sec['key']}/all", sort=order)).get("Metadata", [])
    except _FAILURES as exc:
        return _text(str(exc), error=True)
    items = [{"key": str(m.get("ratingKey")), "title": m.get("title"), "year": m.get("year"),
              "seasons": m.get("childCount"), "unwatched": (m.get("leafCount", 0) - m.get("viewedLeafCount", 0)) if want == "show" else None,
              "watched": bool(m.get("viewCount")) if want == "movie" else None}
             for m in raw if m.get("ratingKey")]
    ui_hook.show("library", section="Cinéma" if want == "movie" else "Séries", items=items)
    recent = ", ".join(str(i["title"]) for i in items[:5])
    return _text(f"{len(items)} {kind} affichés ({sec.get('title')}). Les plus récents : {recent}.")


# ── Vue d'ensemble de la maison (fenêtre Maison de l'interface) ─────────────

_TABLETS = __import__("jarvis_core.socle.config.foyer", fromlist=["tablets"]).tablets()  # ~/.config/jarvis/foyer.json


def _screen_minutes(ha: HomeAssistantAdapter, entities: list[str]) -> dict[str, int]:
    """Minutes « allumée » depuis minuit, d'après l'historique de présence HA.

    Un iPad coupe son Wi-Fi écran éteint : la présence réseau suit l'écran — une
    approximation du temps d'écran, pas le « Temps d'écran » d'Apple.
    """
    from datetime import datetime

    now = datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    path = (f"/api/history/period/{parse.quote(start.isoformat())}?filter_entity_id={','.join(entities)}"
            f"&end_time={parse.quote(now.isoformat())}&minimal_response&no_attributes")
    out = {e: 0 for e in entities}
    for series in ha._get(path):
        if not series:
            continue
        eid = series[0].get("entity_id")
        on_since = None
        for st in series:
            t = datetime.fromisoformat(st.get("last_changed", st.get("last_updated")).replace("Z", "+00:00"))
            t = max(t, start)
            if st.get("state") == "on" and on_since is None:
                on_since = t
            elif st.get("state") != "on" and on_since is not None:
                out[eid] += int((t - on_since).total_seconds() // 60); on_since = None
        if on_since is not None:
            out[eid] += int((now - on_since).total_seconds() // 60)
    return out


def _home_snapshot() -> dict[str, Any]:
    ha = _ha()
    states = {e["entity_id"]: e for e in ha._get("/api/states")}
    st = lambda i: states.get(i, {}).get("state")
    attr = lambda i, k: states.get(i, {}).get("attributes", {}).get(k)
    tvs = [
        {"nom": "TV chambre · Apple TV", "allumee": st("binary_sensor.apple_tv_chambre") == "on",
         "etat": st("media_player.chambre_chambre"), "app": attr("media_player.chambre_chambre", "app_name"),
         "titre": attr("media_player.chambre_chambre", "media_title")},
        {"nom": "TV salon · Freebox Player", "allumee": st("binary_sensor.freebox_player") == "on",
         "etat": st("media_player.freebox_player_pop_2"), "app": attr("media_player.freebox_player_pop_2", "app_name") or attr("media_player.freebox_player_pop_2", "source"),
         "titre": attr("media_player.freebox_player_pop_2", "media_title")},
        {"nom": "TV Sony Bravia", "allumee": st("binary_sensor.tv_sony_bravia") == "on"},
        {"nom": "TV Samsung", "allumee": st("binary_sensor.tv_samsung") == "on"},
    ]
    lavage = {"etat": st("sensor.buanderie_lave_linge_etat_de_la_machine"), "tache": st("sensor.buanderie_lave_linge_etat_de_la_tache"),
              "fin": st("sensor.buanderie_lave_linge_heure_de_fin"), "puissance_w": st("sensor.buanderie_lave_linge_puissance"),
              "connecte": st("binary_sensor.lave_linge_samsung") == "on"}
    freebox = {"internet": st("binary_sensor.freebox_server_etat_du_reseau_etendu_wan") == "on",
               "debit_down": st("sensor.freebox_v9_r1_vitesse_de_telechargement"), "debit_up": st("sensor.freebox_v9_r1_vitesse_d_envoi"),
               "temperature": st("sensor.freebox_v9_r1_temperature_1"), "appels_manques": st("sensor.freebox_v9_r1_appels_manques")}
    try:
        minutes = _screen_minutes(ha, list(_TABLETS))
    except Exception:  # noqa: BLE001
        minutes = {}
    tablettes = [{"nom": n, "allumee": st(e) == "on", "minutes": minutes.get(e)} for e, n in _TABLETS.items()]
    presence = [{"nom": e["attributes"].get("friendly_name"), "en_ligne": e["state"] == "on"}
                for i, e in states.items() if i.startswith("binary_sensor.") and e["attributes"].get("device_class") in (None, "connectivity")
                and i in {"binary_sensor.freebox_server", "binary_sensor.repeteur_wi_fi", "binary_sensor.nuc", "binary_sensor.proliant_plex",
                          "binary_sensor.proliant_ilo", "binary_sensor.galaxy_a26", "binary_sensor.hp_mini_salon"}]
    return {"tvs": tvs, "lave_linge": lavage, "freebox": freebox, "tablettes": tablettes, "appareils": presence}


def _network_devices() -> list[dict[str, Any]]:
    import subprocess
    from pathlib import Path

    scan = Path.home() / ".config/omarchy/plugins/nosignal.network-scan/scan.sh"
    if not scan.is_file():
        return []
    out = subprocess.run(["sh", str(scan), "fast"], capture_output=True, text=True, timeout=60).stdout
    devs = []
    for line in out.splitlines():
        if line.startswith("##DEV "):
            try:
                d = json.loads(line[6:])
            except ValueError:
                continue
            devs.append({"ip": d["ip"], "nom": d.get("name") or "", "fabricant": d.get("vendor") or "", "modele": d.get("model") or "",
                         "routeur": d.get("gw"), "moi": d.get("self")})
    return devs


@tool(
    "home_overview",
    "Vue d'ensemble de la maison, affichée dans la fenêtre Maison de l'interface : les TV (allumées, "
    "appli ou programme en cours), le lave-linge (état, heure de fin), la Freebox (internet, débits, "
    "appels manqués), le temps d'écran approximatif des tablettes des filles aujourd'hui, et tous les "
    "appareils connectés au réseau (téléphones, ordinateurs, imprimante, box…).",
    {},
)
async def home_overview(_: dict[str, Any]) -> dict[str, Any]:
    from jarvis_core.socle.util import ui_hook

    try:
        data = await asyncio.to_thread(_home_snapshot)
    except Exception as exc:  # noqa: BLE001
        return _text(f"maison indisponible : {exc}", error=True)
    try:
        data["reseau"] = await asyncio.to_thread(_network_devices)
    except Exception:  # noqa: BLE001 — scan trop long : la maison s'affiche quand même
        data["reseau"] = []
    ui_hook.show("home", **data)
    return _json({k: v for k, v in data.items() if k != "reseau"} | {"appareils_reseau": len(data["reseau"])})


HOUSE_TOOLS = [house_devices, house_command, house_service, plex_play, plex_search, plex_library, home_overview]

__all__ = ["HOUSE_TOOLS"]
