"""Temps d'écran des iPads des enfants (14/10) : une notification quand l'un d'eux dépasse `JARVIS_TABLETTE_MAX_MIN`
minutes dans la journée (300, soit 5 h). Seuls les iPads comptent (le nom ou l'entité contient « ipad »).

Mesure : les minutes « allumée » depuis minuit d'après l'historique de présence de Home Assistant
(`house_tools._screen_minutes`) ; un iPad coupe son Wi-Fi écran éteint, c'est donc une APPROXIMATION du temps d'écran,
pas le « Temps d'écran » d'Apple. Lecture seule : rien n'est bloqué ni coupé.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

ETAT = Path.home() / ".local/state/jarvis/tablettes-prevenus.json"


def seuil_min() -> int:
    try:
        return max(10, int(os.environ.get("JARVIS_TABLETTE_MAX_MIN", "300")))
    except ValueError:
        return 300


def ipads() -> dict[str, str]:
    """Entité Home Assistant → nom, pour les seuls iPads du foyer (~/.config/jarvis/foyer.json)."""
    from jarvis_core.socle.config.foyer import tablets

    return {e: n for e, n in tablets().items() if "ipad" in f"{e} {n}".lower()}


def minutes() -> dict[str, int]:
    """Nom → minutes d'écran aujourd'hui (approximation par la présence réseau)."""
    cibles = ipads()
    if not cibles:
        return {}
    from jarvis_core.modules.maison.home_assistant.house_tools import _ha, _screen_minutes

    m = _screen_minutes(_ha(), list(cibles))
    return {cibles[e]: v for e, v in m.items()}


def duree(minutes_: int) -> str:
    return f"{minutes_ // 60} h {minutes_ % 60:02d}"


class Suivi:
    """Une seule alerte par iPad et par jour, même si le Core redémarre entre-temps (gardé sur disque)."""

    def __init__(self) -> None:
        try:
            self.prevenus: set[str] = set(json.loads(ETAT.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            self.prevenus = set()

    def _garder(self) -> None:
        try:
            ETAT.parent.mkdir(parents=True, exist_ok=True)
            ETAT.write_text(json.dumps(sorted(self.prevenus)), encoding="utf-8")
        except OSError:
            pass

    def verifier(self) -> None:
        jour = time.strftime("%Y-%m-%d")
        self.prevenus = {k for k in self.prevenus if k.startswith(jour)}
        limite = seuil_min()
        for nom, m in minutes().items():
            cle = f"{jour}|{nom}"
            if m >= limite and cle not in self.prevenus:
                self.prevenus.add(cle)
                self._garder()
                from .evenements import publier

                publier("tablettes", "temps_ecran",
                        f"{nom} a dépassé {duree(limite)} d'écran aujourd'hui : {duree(m)} depuis minuit.",
                        priorite=4, cle=f"tablettes|{cle}")


__all__ = ["Suivi", "duree", "ipads", "minutes", "seuil_min"]
