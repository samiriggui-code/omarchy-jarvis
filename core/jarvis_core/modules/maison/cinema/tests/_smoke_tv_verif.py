"""Vérification réelle des télés (12/10) : verdicts, raisons, et plex_play / tv_app qui ne mentent plus.
Sans télé ni Plex : mesures simulées.

    cd core && .venv/bin/python -m jarvis_core._smoke_tv_verif
"""
from __future__ import annotations

import asyncio

from jarvis_core.modules.maison.cinema import tv_verif as T

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def V(genre="plex", applis=("com.google.android.apps.mediashell",), mesures=()):
    v = T.Verification(id="t", piece="salon", genre=genre, titre="Farscape", cle="42", applis=applis)
    v.mesures = list(mesures)
    return v


def L(state, off):
    return {"state": state, "offset_ms": off, "duration_ms": 2_654_000, "title": "Farscape"}


def main() -> int:
    cast = "com.google.android.apps.mediashell"
    # Lecture Plex
    v = V(mesures=[T.Mesure(0, "on", cast, L("playing", 10_000)), T.Mesure(2.5, "on", cast, L("playing", 12_600))])
    check("lecture qui avance + bonne appli → Confirmé", T.evaluer(v)[0] == "confirme", str(T.evaluer(v)))
    v = V(mesures=[T.Mesure(0, "on", cast, L("playing", 10_000))])
    check("une seule mesure → En attente (pas de preuve de progression)", T.evaluer(v)[0] == "attente")
    v = V(mesures=[T.Mesure(0, "on", "net.oqee.androidtv", None), T.Mesure(20, "on", "net.oqee.androidtv", None)])
    s, r = T.evaluer(v)
    check("box restée sur OQEE → Non confirmé, raison « restée sur OQEE »", s == "non_confirme" and "OQEE" in r, r)
    v = V(mesures=[T.Mesure(0, "on", cast, None), T.Mesure(20.5, "on", cast, None)])
    s, r = T.evaluer(v)
    check("HA dit « playing » mais Plex ne voit rien (cas du 11/10) → Non confirmé", s == "non_confirme" and "Plex ne voit aucune" in r, r)
    v = V(mesures=[T.Mesure(0, "on", cast, L("playing", 22)), T.Mesure(21, "on", cast, L("playing", 22))])
    s, r = T.evaluer(v)
    check("position figée → Non confirmé, « ne progresse pas »", s == "non_confirme" and "ne progresse pas" in r, r)
    v = V(mesures=[T.Mesure(21, "off", "", None)])
    check("télé éteinte → Non confirmé, « restée éteinte »", "éteinte" in T.evaluer(v)[1])
    v = V(mesures=[T.Mesure(0, "on", "net.oqee.androidtv", L("playing", 1000)), T.Mesure(2.5, "on", "net.oqee.androidtv", L("playing", 4000))])
    check("Plex avance mais la box affiche OQEE → pas Confirmé", T.evaluer(v)[0] != "confirme")
    # Appli
    v = V(genre="app", applis=("com.netflix.ninja", "Netflix"), mesures=[T.Mesure(1.2, "on", "com.netflix.ninja")])
    check("appli demandée au premier plan → Confirmé", T.evaluer(v)[0] == "confirme")
    v = V(genre="app", applis=("com.netflix.ninja", "Netflix"), mesures=[T.Mesure(20, "on", "net.oqee.androidtv")])
    check("appli jamais au premier plan → Non confirmé avec l'appli vue", "OQEE" in T.evaluer(v)[1])

    # Boucle complète : mesures toutes les périodes jusqu'au verdict, chaque étape montrée, sans URL ni adresse
    vues: list[dict] = []
    seq = iter([T.Mesure(0, "on", cast, L("playing", 5000)), T.Mesure(0.1, "on", cast, L("playing", 8000))])

    async def mes(v):
        return next(seq)

    s, r = asyncio.run(T.verifier("salon", "plex", "Farscape", cle="42", applis=(cast,), montrer=vues.append, mesure=mes, periode_s=0.01))
    check("boucle : En attente puis Confirmé, montré à chaque mesure", s == "confirme" and vues[0]["statut"] == "attente"
          and vues[-1]["statut"] == "confirme", str([x["statut"] for x in vues]))
    texte = str(vues)
    check("rien de sensible à l'écran (pas d'URL, de jeton ni d'adresse)", "http" not in texte and "Token" not in texte and "32400" not in texte)
    check("la fenêtre reçoit position et durée", vues[-1]["position_ms"] == 8000 and vues[-1]["duree_ms"] == 2_654_000)

    # plex_play : plus jamais « ok » sans preuve
    from jarvis_core.modules.maison.home_assistant import house_tools as H

    class FauxPlex:
        async def execute(self, title, room=None):
            return {"ok": True, "action": "play", "title": "Farscape saison 1 épisode 3", "rating_key": "42", "room": room}

    async def non(*a, **k):
        return "non_confirme", "la box est restée sur OQEE"

    async def oui(*a, **k):
        return "confirme", "la lecture tourne et avance"

    async def rien(*a, **k):
        return None

    real = (H._px, T.verifier, H._reveiller)
    H._px, H._reveiller = (lambda: FauxPlex()), rien
    try:
        T.verifier = non
        r = asyncio.run(H.plex_play.handler({"title": "Farscape", "room": "salon"}))
        txt = r["content"][0]["text"]
        check("plex_play non confirmé → erreur explicite (Jarvis le dit)", r.get("is_error") and "NON CONFIRMÉ" in txt and "OQEE" in txt, txt)
        T.verifier = oui
        r = asyncio.run(H.plex_play.handler({"title": "Farscape", "room": "salon"}))
        txt = r["content"][0]["text"]
        check("plex_play confirmé → ok avec la preuve, sans identifiant interne", not r.get("is_error") and '"confirme": true' in txt
              and "rating_key" not in txt, txt)
    finally:
        H._px, T.verifier, H._reveiller = real

    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())
