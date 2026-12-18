"""Le cockpit Maison sur le bureau : les routes du vrai serveur des Paramètres (`reglages_http`), Home Assistant simulé.

    cd core && .venv/bin/python -m jarvis_core.tests maison_bureau
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="jarvis-maison-"))
os.environ.update(HOME=str(TMP), JARVIS_CONFIG=str(TMP / "jarvis.toml"), JARVIS_SECRETS_FICHIER="1", JARVIS_TABLETTE_DIR=str(TMP / "tablette"))
FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def principal() -> None:
    from jarvis_core.surfaces import reglages_http as H
    from jarvis_core.modules.maison.appareils import bibliotheque as B
    from jarvis_core.modules.satellites.android import tablette as T, tablette_maison as M

    appels: list[tuple] = []

    async def etats() -> dict:
        return {"appareils": [{"id": "a"}]}

    async def commande(*a: object) -> dict:
        appels.append(a)
        return {"ok": a[0] == "light.salon"} | ({} if a[0] == "light.salon" else {"erreur": "refusé"})
    M.etats, M.commande = etats, commande
    (T.DOSSIER / "appareils").mkdir(parents=True)
    (T.DOSSIER / "appareils" / "box.png").write_bytes(b"\x89PNGfaux")
    srv = H.demarrer(0)
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def lire(chemin: str) -> tuple[int, bytes, str]:
        try:
            with urllib.request.urlopen(base + chemin, timeout=4) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), ""

    def poster(corps: dict, jeton: str) -> int:
        rq = urllib.request.Request(base + "/maison/commande", json.dumps(corps).encode(), method="POST",
                                    headers={"Content-Type": "application/json", "X-Jarvis-Jeton": jeton})
        try:
            with urllib.request.urlopen(rq, timeout=4) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    check("les états du cockpit", json.loads(lire("/maison/etats")[1])["appareils"] == [{"id": "a"}])
    une = next(iter(B.fiches()))
    check("une fiche de la bibliothèque", json.loads(lire(f"/maison/fiche/{une}")[1])["id"] == une)
    check("une fiche inconnue", lire("/maison/fiche/nimporte")[0] == 404)
    code, brut, genre = lire("/maison/photo/box.png")
    check("une photo", code == 200 and brut.startswith(b"\x89PNG") and genre == "image/png")
    check("pas de sortie du dossier des photos", lire("/maison/photo/..%2F..%2Fappareils.png")[0] == 404)
    check("une commande sans jeton n'arrive pas à Home Assistant", poster({"entite": "light.salon", "action": "on"}, "faux") == 403 and not appels)
    check("avec le jeton, elle passe", poster({"entite": "light.salon", "action": "on", "valeur": 5}, H.jeton()) == 200 and appels[-1][:3] == ("light.salon", "on", 5))
    check("un refus de la liste fermée revient en erreur", poster({"entite": "lock.porte", "action": "on"}, H.jeton()) == 400)
    srv.shutdown()


if __name__ == "__main__":
    principal()
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
