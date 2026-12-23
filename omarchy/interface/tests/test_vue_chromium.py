#!/usr/bin/env python3
"""Vue Chromium sans Chromium ni Hyprland : au (re)démarrage de la surcouche, une fenêtre restée affichée est rangée
sur le bureau caché (sinon : écran blanc plein écran, 19/12) ; déjà affichée par la surcouche, on n'y touche pas.
  python3 omarchy/interface/tests/test_vue_chromium.py
"""
import contextlib
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import vue_chromium as V  # noqa: E402

envoyes: list[str] = []
V._hypr = lambda *c: envoyes.extend(c)
V.VueChromium._adresse = staticmethod(lambda: "0xhud")


def vue(affichee: bool) -> V.VueChromium:
    v = object.__new__(V.VueChromium)          # sans __init__ : pas de fil de connexion
    v.affichee, v.precedente = affichee, None
    v.fenetre = V._Fenetre(v)
    return v


def main() -> None:
    with contextlib.redirect_stderr(io.StringIO()):
        assert vue(False)._ranger_au_demarrage() is False, "rappel GLib : une seule fois"
    assert any('fullscreen' in c and 'unset' in c and '0xhud' in c for c in envoyes), envoyes
    assert any(f'workspace = "{V.ESPACE}"' in c and '0xhud' in c for c in envoyes), envoyes
    envoyes.clear()
    vue(True)._ranger_au_demarrage()
    assert envoyes == [], "déjà affichée par la surcouche : on n'y touche pas"
    course_a_la_reconnexion()
    print("test_vue_chromium : OK")


def course_a_la_reconnexion() -> None:
    """Chromium se ferme pendant qu'on s'y relie (son port répondait encore, 21/12 13:14) : relance aussitôt, sans
    « Connection refused » dans le journal (le diagnostic y voyait un service en panne) ni attente de 5 s."""
    import threading
    import urllib.error

    versions = iter([True, False])                  # /json/version : répond, puis plus rien

    def http(chemin: str, methode: str = "GET") -> object:
        if chemin == "/json/version" and next(versions, False):
            return {}
        raise urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))

    fils: list[object] = []
    attentes: list[float] = []
    v = object.__new__(V.VueChromium)
    v._verrou, v._connexion, v.url = threading.Lock(), False, "http://127.0.0.1/"
    avant = (V._http_json, V.threading.Thread, V.time.sleep)
    V._http_json = http
    V.threading.Thread = lambda target=None, daemon=None: type("F", (), {"start": lambda s: fils.append(target)})()
    V.time.sleep = attentes.append
    journal = io.StringIO()
    try:
        with contextlib.redirect_stderr(journal):
            v._connecter()
    finally:
        V._http_json, V.threading.Thread, V.time.sleep = avant
    assert "refused" not in journal.getvalue(), journal.getvalue()
    assert "fermé pendant la reconnexion" in journal.getvalue(), journal.getvalue()
    assert fils == [v._connecter] and v._connexion is False, "un nouvel essai part, verrou rendu"
    assert sum(attentes) < 5, f"pas d'attente de 5 s : {attentes}"


if __name__ == "__main__":
    main()
