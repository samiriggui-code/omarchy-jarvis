"""Outil freebox (12/10) : programme télé, téléchargements (jamais sans oui), enregistrements. Box simulée.

    cd core && .venv/bin/python -m jarvis_core.tests freebox
"""
from __future__ import annotations

import asyncio
import json
import time

from jarvis_core.modules.maison.cinema import freebox_tools as F

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(("  OK  " if ok else "  ÉCHEC ") + label + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def main() -> int:
    t = F.moment("soir")
    appels: list = []

    def api(chemin, data=None, methode=None):
        appels.append((chemin, data, methode))
        if chemin.startswith("/tv/epg/by_channel/uuid-1/"):
            return {"a": {"date": t - 600, "duration": 3900, "title": "Cat's Eyes", "category_name": "Série"}}
        if chemin.startswith("/tv/epg/by_channel/"):
            return {}
        if chemin == "/downloads/add":
            return {"id": 7}
        return []

    F._api = api
    F._chaines = (time.monotonic(), {1: {"uuid": "uuid-1", "nom": "TF1"}, 2: {"uuid": "uuid-2", "nom": "France 2"}, 7: {"uuid": "uuid-7", "nom": "Arte"}})
    import jarvis_core.modules.bureau.systeme.apps_tools as A
    vu: list = []
    A._show = lambda *a, **k: vu.append(a)
    check("« TF1 », « la 7 », « france 2 » → numéros", (F.trouver_chaine("TF1"), F.trouver_chaine("la 7"), F.trouver_chaine("france 2")) == (1, 7, 2))
    check("« ce soir » = 21 h 10, « 20h45 » compris", F.moment("20h45") != t and time.strftime("%H:%M", time.localtime(t)) == "21:10")
    r = asyncio.run(F.freebox.handler({"action": "programme"}))
    progs = json.loads(r["content"][0]["text"])
    check("programme du soir : le programme EN COURS à 21 h 10 (commencé à 21 h 00)", progs[0]["titre"] == "Cat's Eyes" and progs[0]["heure"] != "", str(progs))
    check("…affiché en tableau dans l'interface", bool(vu) and vu[0][1][0]["type"] == "table")
    r = asyncio.run(F.freebox.handler({"action": "telecharger", "url": "https://exemple.fr/film.mkv"}))
    check("téléchargement SANS son oui → refusé, rien d'envoyé à la box", r.get("is_error") and not any(c[0] == "/downloads/add" for c in appels))
    r = asyncio.run(F.freebox.handler({"action": "telecharger", "url": "file:///etc/passwd"}))
    check("adresse non web → refusée", r.get("is_error"))
    from jarvis_core.socle.securite import owner_gate
    owner_gate.heard("oui")                       # son oui, dit après la demande : vérifié par le Core (owner_gate)
    r = asyncio.run(F.freebox.handler({"action": "telecharger", "url": "https://exemple.fr/film.mkv"}))
    check("après son oui → lancé", not r.get("is_error") and ("/downloads/add", {"download_url": "https://exemple.fr/film.mkv"}, None) in appels)
    asyncio.run(F.freebox.handler({"action": "pause", "id": 7}))
    check("pause d'un téléchargement", ("/downloads/7", {"status": "stopped"}, "PUT") in appels)
    # Chaîne : le programme annoncé par la box est lu APRÈS OQEE (toybox n'a pas grep -A), et comparé au guide.
    sortie = ("package=com.google.android.youtube.tv\n      metadata: size=5, description=Une vidéo, Nubo, null\n"
              "      package=net.oqee.androidtv\n      metadata: size=1, description=9-1-1 - S05E06, null, null")

    async def adb(cmd):
        return sortie if "media_session" in cmd else "mCurrentFocus=Window{u0 net.oqee.androidtv/.ui.player.v2.PlayerActivity}"

    check("titre annoncé par Free TV lu (pas celui de YouTube)", asyncio.run(F.programme_affiche(adb)) == "9-1-1 - S05E06")
    F.programme_a = lambda n, t: {"titre": "9-1-1", "numero": n, "chaine": "6ter"}
    F._chaines = (time.monotonic(), {22: {"uuid": "u22", "nom": "6ter"}})
    ok, raison = asyncio.run(F.mettre_chaine(22, adb))
    check("6ter : le titre annoncé correspond au guide → confirmé", ok, raison)
    F.programme_a = lambda n, t: {"titre": "Quotidien", "numero": n, "chaine": "6ter"}
    F.asyncio.sleep = _vite
    ok, raison = asyncio.run(F.mettre_chaine(22, adb))
    check("titre différent du guide → NON confirmé, dit tel quel", not ok and "9-1-1" in raison and "Quotidien" in raison, raison)
    print("tout est vert" if not FAILS else f"{len(FAILS)} échec(s)")
    return 1 if FAILS else 0


async def _vite(_s: float) -> None:
    return None


if __name__ == "__main__":
    raise SystemExit(main())
