#!/usr/bin/env python3
"""Écrans de la surcouche (Lot 1) sans Hyprland : moniteurs simulés.
  python3 omarchy/interface/tests/test_espace_ecrans.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import espace_ecrans as E  # noqa: E402
import hypr_ipc as H  # noqa: E402

DP2 = {"id": 0, "name": "DP-2", "width": 1920, "height": 1080, "x": 0, "y": 0, "scale": 1.0, "refreshRate": 60.0,
       "focused": True, "transform": 0, "reserved": [0, 26, 0, 0]}
K4 = {"id": 1, "name": "HDMI-A-1", "width": 3840, "height": 2160, "x": 1920, "y": 0, "scale": 1.5, "refreshRate": 59.94,
      "focused": False, "transform": 0, "reserved": [0, 0, 0, 0]}
PORTRAIT = {"id": 2, "name": "DP-3", "width": 2560, "height": 1440, "x": 4480, "y": 0, "scale": 1.0, "transform": 1}
ETEINT = {"id": 3, "name": "DP-4", "width": 1920, "height": 1080, "disabled": True}


def main() -> None:
    l = E.ecrans([DP2, K4, PORTRAIT, ETEINT, "pas un écran"])
    assert [e["nom"] for e in l] == ["DP-2", "HDMI-A-1", "DP-3"], "écran éteint et entrée invalide écartés"
    dp2, k4, por = l
    assert (dp2["l"], dp2["h"], dp2["reserve"], dp2["hz"], dp2["actif"]) == (1920, 1080, [0, 26, 0, 0], 60, True)
    assert (k4["l"], k4["h"], k4["lp"], k4["echelle"], k4["x"]) == (2560, 1440, 3840, 1.5, 1920), k4
    assert (por["l"], por["h"]) == (1440, 2560), "écran tourné : largeur et hauteur échangées"
    assert por["reserve"] == [0, 0, 0, 0], "sans champ reserved : rien de réservé"

    clients = [{"address": "0xhud", "monitor": 1}, {"address": "0xautre", "monitor": 9}]
    assert E.ecran_de("0xhud", l, clients)["nom"] == "HDMI-A-1", "l'écran de la fenêtre de l'interface"
    assert E.ecran_de("0xautre", l, clients)["nom"] == "DP-2", "écran inconnu : l'écran actif"
    assert E.ecran_de(None, l, clients)["nom"] == "DP-2", "sans fenêtre (WebKit) : l'écran actif"
    assert E.ecran_de(None, [k4, por], [])["nom"] == "HDMI-A-1", "aucun actif : le premier"
    assert E.ecran_de("0xhud", [], clients) is None, "aucun écran"

    assert H._fil("j/monitors") == "j/monitors" and H._fil("dispatch x") == "/dispatch x"
    assert H._argv("j/clients") == ["hyprctl", "clients", "-j"]
    assert H._argv("dispatch hl.dsp.focus({ window = \"address:0x1\" })")[:2] == ["hyprctl", "dispatch"]
    print("test_espace_ecrans : OK")


if __name__ == "__main__":
    main()
