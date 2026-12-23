"""Hyprland par ses sockets, pour la surcouche (Lot 1, 19/12) : bibliothèque standard seulement (Python système).

- `requete("j/monitors")` : une requête sur `.socket.sock` (comme `hyprctl monitors -j`), repli sur hyprctl si le socket
  ne répond pas ; jamais plus de `delai` secondes.
- `json_("monitors")` : la réponse lue en JSON, ou `defaut`.
- `Ecoute(rappel)` : un fil qui lit `.socket2.sock` (évènements « nom>>données ») et se reconnecte seul.

Même forme de requête que le Core (core/jarvis_core/connexions/omarchy/hypr.py) : `j/clients` tel quel, `dispatch X`
part en `/dispatch X`.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

DELAI = 1.5


def dossier() -> Path | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hypr" / sig


def _fil(texte: str) -> str:
    texte = texte.strip()
    return texte if "/" in texte.split(" ", 1)[0] else "/" + texte


def _argv(texte: str) -> list[str]:
    drapeaux, _, reste = _fil(texte).partition("/")
    tete, _, arg = reste.partition(" ")
    return ["hyprctl", tete] + ([arg] if arg else []) + [f"-{c}" for c in drapeaux]


def requete(texte: str, delai: float = DELAI) -> str | None:
    """La réponse de Hyprland, ou None (pas de Hyprland, délai dépassé)."""
    d = dossier()
    if d is not None:
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(delai)
                s.connect(str(d / ".socket.sock"))
                s.sendall(_fil(texte).encode())
                morceaux = []
                while chunk := s.recv(65536):
                    morceaux.append(chunk)
                return b"".join(morceaux).decode(errors="replace")
        except OSError:
            pass
    try:
        return subprocess.run(_argv(texte), capture_output=True, text=True, timeout=delai).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None


def json_(quoi: str, defaut: Any = None, delai: float = DELAI) -> Any:
    out = requete(f"j/{quoi}", delai)
    try:
        return json.loads(out) if out else defaut
    except ValueError:
        return defaut


def dispatch(*commandes: str, delai: float = DELAI) -> None:
    for c in commandes:
        requete(f"dispatch {c}", delai)


class Ecoute(threading.Thread):
    """Évènements Hyprland → `rappel(nom, donnees)` (appelé dans CE fil : au rappelant de repasser par GLib)."""

    def __init__(self, rappel: Callable[[str, str], None], noms: frozenset[str] | None = None) -> None:
        super().__init__(daemon=True, name="hypr-evenements")
        self.rappel, self.noms = rappel, noms
        self.connecte = False

    def run(self) -> None:
        while True:
            d = dossier()
            if d is None:
                return
            try:
                with socket.socket(socket.AF_UNIX) as s:
                    s.connect(str(d / ".socket2.sock"))
                    self.connecte = True
                    tampon = b""
                    while chunk := s.recv(4096):
                        tampon += chunk
                        while b"\n" in tampon:
                            ligne, tampon = tampon.split(b"\n", 1)
                            nom, sep, donnees = ligne.decode(errors="replace").partition(">>")
                            if sep and (self.noms is None or nom in self.noms):
                                try:
                                    self.rappel(nom, donnees)
                                except Exception as exc:   # un rappel en erreur ne coupe pas l'écoute
                                    print(f"[hypr] rappel {nom} : {exc!r}", flush=True)
            except OSError:
                pass
            self.connecte = False
            time.sleep(2)
