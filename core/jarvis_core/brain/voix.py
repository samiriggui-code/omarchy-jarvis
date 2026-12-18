"""Répliques préenregistrées (pack vocal ElevenLabs de Jarvis) déclenchées par le code, sans passer par le cerveau.

`cue("evenement")` joue tout de suite une réplique du cache vocal (core/data/voice/cache/jarvis3/manifest.json) : instantané,
gratuit, la vraie voix de Jarvis. Elle est sautée si quelqu'un parle ou si Jarvis parle déjà (jamais par-dessus).

Les règles de la banque (`Regles`, une instance partagée `REGLES`), reprises telles quelles par Cindy (jarvisCuePlayer.ts) :
  - jamais par-dessus la voix principale : sautée si la voix joue, coupée dans les 120 ms (`COUPURE_S`) quand elle commence ;
  - une à la fois, avec le silence `pause_ms` de la réplique avant la suivante (au moins `ECART_MIN_S`) ;
  - une réplique trop en retard (`RETARD_MAX_S` après la demande) n'est plus dite ; une réplique finale n'expire pas ;
  - jamais deux fois la même phrase de suite (`a_eviter()`, passé à `VoiceCache.play(eviter=…)`) ;
  - interrupteurs par famille : démarrage (`boot_*`), attente (`att_*`), système (tout le reste).
    `JARVIS_REPLIQUES_OFF="attente,systeme"` coupe les familles citées (relu à chaque réplique).
Le lecteur (desktop/agent.py, `say_cached` et `_play`) les consulte ; `cue()` applique déjà l'interrupteur de famille.
"""
from __future__ import annotations

import os
import threading
import time
import unicodedata
from collections import deque
from typing import Any, Callable

FAMILLES = ("demarrage", "attente", "systeme")
COUPURE_S = 0.12          # la voix principale commence : la réplique en cours est coupée dans ce délai
ECART_MIN_S = 0.15        # silence minimal entre deux répliques, même sans `pause_ms`
RETARD_MAX_S = 4.0        # au-delà, une réplique demandée n'est plus dite (la situation a changé)
MEMOIRE = 6               # phrases récentes écartées tant qu'il reste une autre variante


def famille(event: str) -> str:
    """`boot_*` → démarrage, `att_*` → attente, tout le reste → système (même partage que Cindy)."""
    e = (event or "").strip().lower()
    if e.startswith("boot_"):
        return "demarrage"
    if e.startswith("att_"):
        return "attente"
    return "systeme"


def familles_coupees() -> frozenset[str]:
    brut = unicodedata.normalize("NFKD", os.environ.get("JARVIS_REPLIQUES_OFF", ""))
    brut = "".join(c for c in brut if not unicodedata.combining(c))      # « démarrage », « système » acceptés
    return frozenset(x.strip().lower() for x in brut.split(",") if x.strip())


def famille_active(event: str) -> bool:
    return famille(event) not in familles_coupees()


class Regles:
    """Ce que le lecteur des répliques doit respecter. Sans son ni réseau : testable seul (_smoke_banque_vocale)."""

    def __init__(self, horloge: Callable[[], float] = time.monotonic) -> None:
        self._t = horloge
        self._verrou = threading.Lock()
        self._fin = -1e9            # fin de la dernière réplique
        self._pause_s = 0.0         # son `pause_ms`
        self._en_cours: str | None = None
        self._recents: deque[str] = deque(maxlen=MEMOIRE)

    def demande(self) -> float:
        """L'heure de la demande, à prendre AVANT toute attente (verrou du lecteur, fichier à lire)."""
        return self._t()

    def refus(self, event: str, demande_a: float, *, voix_occupee: bool, final: bool = False) -> str | None:
        """None si la réplique peut être dite maintenant, sinon la raison (pour le journal)."""
        if not famille_active(event):
            return "famille coupée"
        if voix_occupee:
            return "voix principale ou écoute en cours"
        with self._verrou:
            if self._en_cours is not None:
                return "une autre réplique joue"
        if not final and self._t() - demande_a > RETARD_MAX_S:
            return "trop en retard"
        return None

    def attente_avant(self) -> float:
        """Secondes à patienter avant de jouer : le `pause_ms` de la précédente (au moins ECART_MIN_S)."""
        with self._verrou:
            return max(0.0, self._fin + max(self._pause_s, ECART_MIN_S) - self._t())

    def a_eviter(self) -> list[str]:
        """Phrases dites récemment, la plus récente en dernier (`VoiceCache.select(eviter=…)`)."""
        with self._verrou:
            return list(self._recents)

    def commence(self, ev: dict[str, Any]) -> None:
        with self._verrou:
            texte = str(ev.get("text") or "")
            self._en_cours = texte
            if texte:
                if texte in self._recents:
                    self._recents.remove(texte)
                self._recents.append(texte)
            p = ev.get("pause_ms")
            self._pause_s = float(p) / 1000 if isinstance(p, (int, float)) and p > 0 else 0.0

    def finie(self) -> None:
        with self._verrou:
            self._en_cours = None
            self._fin = self._t()

    def joue(self) -> bool:
        with self._verrou:
            return self._en_cours is not None

    @staticmethod
    def a_couper(source_voix: str | None) -> bool:
        """La voix qui commence doit-elle couper la réplique en cours ? Oui, sauf une autre réplique du cache."""
        return source_voix != "cache"


REGLES = Regles()


def cue(event: str, **bindings: str) -> None:
    from jarvis_core.socle.util import ui_hook

    if ui_hook.cue is None or not famille_active(event):
        return
    try:
        ui_hook.cue(event, bindings or None)
    except Exception:  # noqa: BLE001 — une réplique manquée ne doit jamais casser l'action
        pass
