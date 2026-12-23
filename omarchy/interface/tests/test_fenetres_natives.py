#!/usr/bin/env python3
"""Lot 2, côté surcouche, sans fenêtre ni Hyprland : « closewindow>>adresse » retire la place de l'appli et prévient la
page ; une appli qui n'est pas posée dans l'interface n'y change rien ; un changement d'écran republie les écrans.
  python3 omarchy/interface/tests/test_fenetres_natives.py
"""
import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import overlay  # noqa: E402

overlay.GLib.idle_add = lambda f, *a: f(*a)      # le fil GTK, simulé : tout de suite


class Faux:
    _appli_fermee = overlay.Overlay._appli_fermee
    _hypr_evenement = overlay.Overlay._hypr_evenement

    def __init__(self) -> None:
        self.trous = {"0x55d1f0a2b3c0": (10, 10, 400, 300), "streaming": (500, 10, 400, 300)}
        self.js: list[str] = []
        self.regions = 0
        self.ecrans = 0

    def _js(self, code: str) -> None:
        self.js.append(code)

    def _region(self) -> None:
        self.regions += 1

    def _ecrans_publier(self, force: bool = False) -> bool:
        self.ecrans += 1
        return False


def main() -> None:
    f = Faux()
    with contextlib.redirect_stderr(io.StringIO()):
        f._hypr_evenement("closewindow", "99aa")                       # appli du bureau, pas dans l'interface
        assert f.js == [] and len(f.trous) == 2 and f.regions == 0, "une appli hors interface ne change rien"
        f._hypr_evenement("closewindow", "55D1F0A2B3C0\n")             # Hyprland : sans 0x ; majuscules tolérées
    assert "0x55d1f0a2b3c0" not in f.trous and "streaming" in f.trous, f.trous
    assert f.regions == 1, "la zone des clics est recalculée"
    assert len(f.js) == 1 and "jarvis-fenetre-native" in f.js[0], f.js
    detail = json.loads(f.js[0].split("detail:", 1)[1].rsplit("}))", 1)[0])
    assert detail == {"adresse": "0x55d1f0a2b3c0", "evt": "fermee"}, detail

    for nom in ("monitoradded", "monitorremovedv2", "configreloaded"):
        f._hypr_evenement(nom, "DP-3")
    f._hypr_evenement("openwindow", "x,y,z,w")
    assert f.ecrans == 3, "seuls les changements d'écran republient les écrans"
    print("test_fenetres_natives : OK")


if __name__ == "__main__":
    main()
