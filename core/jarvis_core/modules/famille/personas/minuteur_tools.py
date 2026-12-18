"""Minuteurs de cuisine à la voix (Gaston, 13/10) : « lance 12 minutes pour les pâtes », plusieurs à la fois.

Même mécanisme que les rappels (`reminder_tools.remind`) : un minuteur systemd utilisateur (`systemd-run
--on-active`), qui survit à un redémarrage du Core, lance à la fin le script `rappel.sh` : une notification, et la
phrase envoyée par l'orbe (`announce …`) que Jarvis dit à voix haute, sans couper personne. Ici, rien n'est écrit dans
le pense-bête : un minuteur de cuisine ne mérite pas une note.
"""
from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable

from claude_agent_sdk import tool

from jarvis_core.socle.util._proc import _run, _text

_M: dict[str, dict[str, Any]] = {}        # unité systemd → {libelle, fin (epoch), duree_s}

# Lanceur remplaçable par les tests : (argv) → (code, sortie).
lancer_cmd: Callable[..., Awaitable[tuple[int, str]]] = _run


def _plie(t: str) -> str:
    from jarvis_core.socle.util.texte import plier_ascii

    return plier_ascii(t or "").strip()


def _duree_texte(s: int) -> str:
    h, reste = divmod(int(s), 3600)
    m, sec = divmod(reste, 60)
    parts = ([f"{h} h"] if h else []) + ([f"{m} minute{'s' if m > 1 else ''}"] if m else []) \
        + ([f"{sec} seconde{'s' if sec > 1 else ''}"] if sec else [])
    return " ".join(parts) or "0 seconde"


def actifs() -> list[dict[str, Any]]:
    """Les minuteurs qui tournent encore, du plus proche au plus lointain (les finis sont oubliés)."""
    now = time.time()
    for u in [u for u, m in _M.items() if m["fin"] <= now]:
        _M.pop(u, None)
    return sorted(({"unite": u, **m, "reste_s": int(m["fin"] - now)} for u, m in _M.items()), key=lambda m: m["fin"])


async def lancer(libelle: str, secondes: int) -> tuple[bool, str]:
    from jarvis_core.modules.communication.agenda.reminder_tools import _SCRIPT_TEXT, SCRIPT

    SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    if not SCRIPT.exists():
        SCRIPT.write_text(_SCRIPT_TEXT, encoding="utf-8")
        SCRIPT.chmod(0o755)
    slug = re.sub(r"[^a-z0-9]+", "-", _plie(libelle)).strip("-")[:24] or "minuteur"
    unite = f"jarvis-minuteur-{slug}-{time.time_ns() // 1_000_000}"
    duree = _duree_texte(secondes)
    phrase = f"Le minuteur {libelle} est terminé : {duree}, c'est l'heure !" if libelle else \
        f"Le minuteur de {duree} est terminé, c'est l'heure !"
    code, out = await lancer_cmd("systemd-run", "--user", "--quiet", f"--on-active={int(secondes)}s", f"--unit={unite}",
                                 str(SCRIPT), f"Minuteur {libelle or ''} : {duree}".replace("  ", " "), phrase)
    if code != 0:
        return False, out[-200:]
    _M[unite] = {"libelle": libelle, "fin": time.time() + secondes, "duree_s": int(secondes)}
    return True, unite


async def fenetre() -> None:
    """Les minuteurs en cours à l'écran, par `display` (brief : chaque capacité a sa fenêtre). Sans interface : sans effet."""
    from jarvis_core.socle.util import ui_hook

    ms = actifs()
    if ui_hook.emit is None or not ms:
        return
    from jarvis_core.modules.corps.interface.display_tools import display

    try:
        await display.handler({"title": "Minuteurs", "panels": [
            {"type": "table", "title": "En cours", "zone": "L", "columns": ["Minuteur", "Durée", "Fin à", "Reste"],
             "rows": [[m["libelle"] or "sans nom", _duree_texte(m["duree_s"]), time.strftime("%H:%M:%S", time.localtime(m["fin"])),
                       _duree_texte(m["reste_s"])] for m in ms]},
            {"type": "progress", "title": "Écoulé", "zone": "R",
             "items": [{"label": m["libelle"] or "sans nom", "value": m["duree_s"] - m["reste_s"], "max": m["duree_s"]} for m in ms]}]})
    except Exception:  # noqa: BLE001
        pass


async def annuler(m: dict[str, Any]) -> None:
    await lancer_cmd("systemctl", "--user", "stop", f"{m['unite']}.timer")
    _M.pop(m["unite"], None)


@tool(
    "minuteur",
    "Minuteurs de cuisine à la voix, plusieurs à la fois : « lance 12 minutes pour les pâtes », « un minuteur de 45 "
    "secondes », « où en sont les minuteurs ? », « annule celui du riz ». action lancer (minutes et/ou secondes, "
    "libelle = pour quoi : « pour les pâtes », « du four ») ; liste ; annuler (libelle, ou tous). À la fin, une "
    "notification et ta voix l'annoncent d'elles-mêmes, même si la recette est en pause. Confirme en une phrase courte.",
    {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["lancer", "liste", "annuler"]},
        "minutes": {"type": "number"}, "secondes": {"type": "integer"}, "libelle": {"type": "string"},
        "tous": {"type": "boolean"}},
     "required": ["action"], "additionalProperties": False},
)
async def minuteur(a: dict[str, Any]) -> dict[str, Any]:
    action = a["action"]
    libelle = re.sub(r"\s+", " ", str(a.get("libelle") or "")).strip()[:40]
    if action == "lancer":
        try:
            secondes = int(round(float(a.get("minutes") or 0) * 60)) + int(a.get("secondes") or 0)
        except (TypeError, ValueError):
            secondes = 0
        if not 5 <= secondes <= 12 * 3600:
            return _text("il faut une durée entre 5 secondes et 12 heures (minutes et/ou secondes)", error=True)
        ok, info = await lancer(libelle, secondes)
        if not ok:
            return _text(f"minuteur impossible : {info}", error=True)
        autres = len(actifs()) - 1
        await fenetre()
        return _text(f"minuteur {libelle + ' ' if libelle else ''}lancé : {_duree_texte(secondes)}"
                     + (f" ({autres} autre(s) en cours)" if autres > 0 else "") + ". Il s'annoncera seul à la fin.")
    if action == "liste":
        ms = actifs()
        if not ms:
            return _text("aucun minuteur en cours")
        await fenetre()
        return _text("; ".join(f"{m['libelle'] or 'sans nom'} : encore {_duree_texte(m['reste_s'])}" for m in ms))
    ms = actifs()
    if a.get("tous"):
        cibles = ms
    else:
        voulu = _plie(libelle).removeprefix("pour ").removeprefix("du ").removeprefix("des ").removeprefix("de ")
        cibles = [m for m in ms if voulu and voulu in _plie(m["libelle"])] or (ms[:1] if len(ms) == 1 and not voulu else [])
    if not cibles:
        return _text("aucun minuteur ne correspond" + (f" à « {libelle} »" if libelle else " (précise lequel)"), error=True)
    for m in cibles:
        await annuler(m)
    return _text(f"{len(cibles)} minuteur(s) annulé(s) : " + ", ".join(m["libelle"] or "sans nom" for m in cibles))


MINUTEUR_TOOLS = [minuteur]

__all__ = ["MINUTEUR_TOOLS", "actifs", "fenetre", "lancer"]
