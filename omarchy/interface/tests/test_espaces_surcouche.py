#!/usr/bin/env python3
"""Espaces de travail (Lot 3), côté surcouche, sans fenêtre ni Hyprland : les messages « espace:… » de la page.
  /usr/bin/python3 omarchy/interface/tests/test_espaces_surcouche.py
"""
import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import espace_dispositions as D  # noqa: E402
import overlay  # noqa: E402
from test_espace_dispositions import CODE, HUD, TERM1  # noqa: E402

envoyes: list[str] = []
clients = [CODE, TERM1, HUD]
overlay.GLib.timeout_add = lambda ms, f, *a: f(*a)
overlay.hypr_ipc.json_ = lambda quoi, *a: {"clients": clients, "workspaces": [{"id": 1, "monitorID": 0}],
                                          "monitors": [{"id": 0, "name": "DP-2", "width": 1920, "height": 1080, "focused": True}]}[quoi]
overlay.hypr_ipc.dispatch = lambda *c, **k: envoyes.extend(c)
_VRAIES = ("_on_page_msg", "_espace_message", "_espace_ignorer", "_espace_commandes", "_espace_rappeler", "_espaces_publier")


class Faux:
    locals().update({n: getattr(overlay.Overlay, n) for n in _VRAIES})
    chromium, visible = True, True
    vue = type("Vue", (), {"plein_ecran": ("0xa1", 1)})()

    def __init__(self, dossier: Path) -> None:
        self.espaces, self.trous, self.recu = D.Magasin(dossier), {"0xb1": (0, 0, 1, 1)}, []

    def _adresse_hud(self) -> str:
        return "0xff"

    def close(self) -> None:
        self.visible = False

    def _js(self, code: str) -> None:
        self.recu.append(json.loads(code.split("detail:", 1)[1].rsplit("}))", 1)[0]))

    def msg(self, m: str) -> dict:
        self._on_page_msg(None, m)
        return self.recu[-1]


def main() -> None:
    global clients
    with tempfile.TemporaryDirectory() as t, contextlib.redirect_stderr(io.StringIO()):
        f = Faux(Path(t) / "espaces")
        assert f.msg("espace:liste") == {"message": "", "espaces": []}
        d = f.msg("espace:enregistrer:Dev: web")
        assert [(e["nom"], e["applis"]) for e in d["espaces"]] == [("Dev: web", [{"nom": "VS Code", "bureau": 1, "ouverte": True}])], (
            "ni l'interface, ni l'appli posée dans un panneau", d)
        i = d["espaces"][0]["id"]
        assert f.espaces.lire(i)["fenetres"][0]["plein"] == 1, "le plein écran prêté à l'interface est retenu"
        assert "nom" in f.msg("espace:enregistrer:   ")["message"], "nom vide : refusé avec un message"
        assert envoyes == [], "lister et enregistrer ne bougent rien"

        clients = [{**CODE, "workspace": {"id": 4}}, HUD]
        n = len(f.recu)
        f._on_page_msg(None, f"espace:rappeler:{i}")
        assert f.visible is False and len(f.recu) == n, "l'interface s'efface d'abord"
        assert any('workspace = "1"' in c and "0xa1" in c for c in envoyes), envoyes
        assert not any("exec" in c or "0xff" in c for c in envoyes), envoyes

        envoyes.clear()
        f.visible = True
        assert f._espace_rappeler(f.espaces.lire(i)["fenetres"]) is False and envoyes == [], "interface rouverte : rien ne bouge"
        clients = [HUD]
        assert f.msg("espace:liste")["espaces"][0]["applis"] == [{"nom": "VS Code", "bureau": 1, "ouverte": False}]
        assert "introuvable" in f.msg("espace:rappeler:../../x")["message"] and f.visible
        assert f.msg(f"espace:supprimer:{i}")["espaces"] == []
        n = len(f.recu)
        f._on_page_msg(None, "espace:autre:x")
        assert len(f.recu) == n, "ordre inconnu : ignoré"
    print("test_espaces_surcouche : OK")


if __name__ == "__main__":
    main()
