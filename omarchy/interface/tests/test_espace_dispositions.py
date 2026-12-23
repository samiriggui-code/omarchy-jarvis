#!/usr/bin/env python3
"""Espaces de travail (Lot 3) sans Hyprland : fenêtres et écrans simulés, fichiers dans un dossier temporaire.
  /usr/bin/python3 omarchy/interface/tests/test_espace_dispositions.py
Vérifie : ce qui est enregistré (jamais un titre ni une adresse web), ce qui est ignoré (interface, bureaux cachés, applis
posées), le rappel (rien ne se lance, rien ne bouge si tout est en place), les écrans changés, les noms et fichiers.
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import espace_dispositions as D  # noqa: E402

DP2 = {"nom": "DP-2", "id": 0, "l": 1920, "h": 1080, "x": 0, "y": 0, "actif": True, "reserve": [0, 26, 0, 0]}
HDMI = {"nom": "HDMI-A-1", "id": 1, "l": 2560, "h": 1440, "x": 1920, "y": 0, "actif": False, "reserve": [0, 0, 0, 0]}


def fen(a, cls, ws, at=(0, 26), size=(900, 600), flottante=False, plein=0, mon=0, **d):
    return {"address": a, "class": cls, "title": "TITRE SECRET", "initialTitle": "TITRE SECRET", "workspace": {"id": ws}, "at": list(at),
            "size": list(size), "floating": flottante, "fullscreen": plein, "monitor": mon, "mapped": True, "hidden": False,
            "pinned": False, "grouped": [], **d}


CODE, TERM1, TERM2 = fen("0xa1", "code", 1), fen("0xb1", "foot", 2), fen("0xb2", "foot", 3, (200, 150), (800, 500), True)
DOC = fen("0xc1", "chrome-docs.google.com__document_d_SECRET-Default", 2, (960, 26))
HUD, WA = fen("0xff", "chrome-127.0.0.1__-Default", 1, plein=2), fen("0xee", "chrome-web.whatsapp.com__-Default", -98)
TOUT = [CODE, TERM1, TERM2, DOC, HUD, WA]


def main() -> None:
    f = D.relever(TOUT, [DP2], ignorer={"0xff"})
    assert [(x["classe"], x["bureau"]) for x in f] == [("code", 1), ("foot", 2), ("chrome-docs.google.com", 2), ("foot", 3)], f
    assert "SECRET" not in json.dumps(f), "ni titre, ni chemin d'une page web"
    assert "0x" not in json.dumps(f), "pas d'adresse de fenêtre : elle change à chaque ouverture"
    epinglee = {**TERM1, "pinned": True}
    assert D.relever([epinglee, {**TERM1, "grouped": ["0xb1", "0x1"]}], [DP2]) == [], "fenêtres épinglées ou groupées laissées"

    # L'interface prend le plein écran à un film : on enregistre ce que le film avait.
    assert D.relever([CODE], [DP2], pleins={"0xa1": 2})[0]["plein"] == 2

    assert D.commandes(f, TOUT, [DP2], {}, ignorer={"0xff"}) == ([], 4, []), "tout est en place : rien ne bouge"

    # Tout a bougé sur le bureau 5 ; le document est fermé.
    bouge = [{**CODE, "workspace": {"id": 5}}, {**TERM1, "workspace": {"id": 5}}, {**TERM2, "at": [10, 40], "size": [300, 300]}, HUD, WA]
    cmds, n, absentes = D.commandes(f, bouge, [DP2], {}, ignorer={"0xff"})
    texte = "\n".join(cmds)
    assert (n, absentes) == (3, ["chrome-docs.google.com"]), (n, absentes)
    assert 'workspace = "1", follow = false, window = "address:0xa1"' in texte and 'workspace = "2", follow = false, window = "address:0xb1"' in texte, texte
    assert 'x = 800, y = 500, exact = true' in texte and 'x = 200, y = 150, exact = true' in texte, texte
    assert texte.index("x = 800") < texte.index("x = 200"), "la taille avant la place"
    assert "0xff" not in texte and "0xee" not in texte, "ni l'interface, ni WhatsApp caché"
    assert "exec" not in texte and "close" not in texte, "rien ne se lance ni ne se ferme"

    # Deux terminaux : chacun garde son bureau, même listés à l'envers.
    assert D.commandes(f, [TERM2, TERM1, CODE, DOC], [DP2], {})[0] == []

    # Flottante ↔ mosaïque, et plein écran.
    cmds, *_ = D.commandes(D.relever([TERM1], [DP2]), [{**TERM1, "floating": True, "fullscreen": 1}], [DP2], {})
    assert 'action = "unset"' in cmds[0] and 'action = "disable"' in cmds[1] and len(cmds) == 2, cmds
    cmds, *_ = D.commandes(D.relever([{**TERM1, "fullscreen": 2}], [DP2]), [TERM1], [DP2], {})
    assert len(cmds) == 1 and 'mode = "fullscreen", action = "set"' in cmds[0], cmds

    # Enregistrée sur un grand écran débranché depuis : ramenée entière dans l'écran qui reste.
    grande = fen("0xd1", "mpv", 4, (1920 + 1500, 900), (2200, 1300), True, mon=1)
    cmds, *_ = D.commandes(D.relever([grande], [DP2, HDMI]), [{**grande, "at": [0, 0], "monitor": 0}], [DP2], {4: 0})
    assert any("x = 1920, y = 1054, exact" in c and "resize" in c for c in cmds), cmds
    assert any("x = 0, y = 26, exact" in c and "move" in c for c in cmds), cmds
    # Le bureau est maintenant sur l'autre écran : la fenêtre y suit son bureau.
    cmds, *_ = D.commandes(D.relever([TERM2], [DP2]), [{**TERM2, "at": [0, 0]}], [DP2, HDMI], {3: 1})
    assert any("x = 2120, y = 150" in c for c in cmds), cmds

    with tempfile.TemporaryDirectory() as t:
        m = D.Magasin(Path(t) / "espaces")
        assert m.liste() == []
        i = m.enregistrer("  Dév   web ", f)
        assert m.lire(i)["nom"] == "Dév web" and m.lire(i)["fenetres"] == f
        assert m.enregistrer("dév WEB", f[:1]) == i and len(m.liste()) == 1, "même nom : remplacé"
        assert len(m.lire(i)["fenetres"]) == 1
        assert m.enregistrer("///", f) and m.enregistrer("🎬", f) and len(m.liste()) == 3, "noms sans lettres : fichiers distincts"
        assert (next((Path(t) / "espaces").iterdir()).stat().st_mode & 0o777) == 0o600
        for mauvais in ("../../etc/passwd", "", "a/b", "x" * 200):
            assert m.lire(mauvais) is None and m.supprimer(mauvais) is False, mauvais
        for nom, fs in (("", f), ("   ", f), ("vide", [])):
            try:
                m.enregistrer(nom, fs)
            except ValueError:
                continue
            raise AssertionError(f"accepté : {nom!r}")
        (Path(t) / "espaces" / "casse-00000000.json").write_text("{pas du json")
        (Path(t) / "espaces" / "forme-00000000.json").write_text('{"nom": "x", "fenetres": [{"bureau": "a"}]}')
        assert len(m.liste()) == 3, "fichier abîmé : ignoré"
        assert m.supprimer(i) and m.lire(i) is None and len(m.liste()) == 2
        for k in range(D.MAX_ESPACES - 2):
            m.enregistrer(f"e{k}", f)
        try:
            m.enregistrer("de trop", f)
        except ValueError:
            pass
        else:
            raise AssertionError("le nombre d'espaces est plafonné")
    print("test_espace_dispositions : OK")


if __name__ == "__main__":
    main()
