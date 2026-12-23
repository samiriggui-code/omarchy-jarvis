"""Greffons, tâche 6 : les routes `/greffons` sur le VRAI serveur des réglages (port libre), avec ses contrôles
d'origine et de jeton ; une compétence installée depuis un faux dépôt `file://`, allumée après le « oui » de samir.

    cd core && .venv/bin/python -m jarvis_core.tests greffons_routes
"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TMP = Path(tempfile.mkdtemp(prefix="jarvis-greffons-"))
os.environ["HOME"] = str(TMP)
os.environ["JARVIS_CONFIG"] = str(TMP / "jarvis.toml")
os.environ["JARVIS_SECRETS_FICHIER"] = "1"
for _cle in ("GIT_DIR", "GIT_WORK_TREE"):
    os.environ.pop(_cle, None)

from jarvis_core.greffons import catalogue  # noqa: E402
from jarvis_core.socle.securite import owner_gate  # noqa: E402
from jarvis_core.surfaces import reglages_http as H  # noqa: E402

BON = "http://127.0.0.1:8768"
SRV = H.demarrer(0)
PORT = SRV.server_address[1]


def req(methode: str, chemin: str, corps: dict | None = None, **entetes: str) -> tuple[int, dict[str, Any]]:
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    h = {"Host": f"127.0.0.1:{PORT}", "Origin": BON, **{k.replace("_", "-"): v for k, v in entetes.items()}}
    brut = json.dumps(corps).encode() if corps is not None else None
    if brut is not None:
        h["Content-Type"] = "application/json"
    c.request(methode, chemin, body=brut, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, (json.loads(data) if data else {})


JETON = req("GET", "/config/jeton")[1].get("jeton", "")


def post(chemin: str, corps: dict | None = None) -> tuple[int, dict[str, Any]]:
    return req("POST", chemin, corps or {}, X_Jarvis_Jeton=JETON)


def etat_de(nom: str) -> str:
    return {g["nom"]: g["etat"] for g in req("GET", "/greffons")[1]["greffons"]}[nom]


def faux_catalogue() -> None:
    d = TMP / "depot"
    d.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    (d / "SKILL.md").write_text("---\nname: essai\nallowed-tools: Read, Bash\n---\n# Essai\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "un"]):
        subprocess.run(["git", "-C", str(d), *args], check=True, env=env, capture_output=True)
    sha = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], check=True, capture_output=True,
                         text=True).stdout.strip()
    cat = TMP / "catalogue.toml"
    cat.write_text(f'[[greffon]]\nnom = "essai"\nsorte = "competence"\ntitre = "Essai"\ndescription = "d"\n'
                   f'depot = "file://{d}"\ncommit = "{sha}"\ngarder = ["SKILL.md"]\n', encoding="utf-8")
    catalogue.CATALOGUE = cat


def test_a_get_liste_les_deux_greffons() -> None:
    code, d = req("GET", "/greffons")
    assert code == 200 and {g["nom"]: g["etat"] for g in d["greffons"]} == {
        "relecture-code": "non installé", "notion": "non installé"}, d
    code, d = req("GET", "/greffons/notion")
    assert code == 200 and "notion-search" in d["outils"]
    assert req("GET", "/greffons/inconnu")[0] == 404


def test_b_ecriture_refusee_sans_jeton() -> None:
    assert req("POST", "/greffons/notion/installer", {})[0] == 403
    assert req("POST", "/greffons/notion/installer", {}, Origin="http://evil.example", X_Jarvis_Jeton=JETON)[0] == 403


def test_c_parcours_competence_avec_accord() -> None:
    faux_catalogue()
    code, d = post("/greffons/essai/installer")
    assert code == 200 and d["greffon"]["etat"] == "coupé", d
    code, d = req("GET", "/greffons/essai")
    assert code == 200 and "allowed-tools" not in d["texte"] and "Bash" in d["retire"] and d["modifie"]
    code, d = post("/greffons/essai", {"actif": True})
    assert code == 409 and d["accord"] == "en attente" and "oui" in d["question"], d
    owner_gate.heard("oui")
    code, d = post("/greffons/essai", {"actif": True})
    assert code == 200 and etat_de("essai") == "allumé", d
    assert post("/greffons/essai/tester")[0] == 200
    assert post("/greffons/essai", {"actif": False})[0] == 200 and etat_de("essai") == "coupé"
    assert post("/greffons/essai/desinstaller")[0] == 200 and etat_de("essai") == "non installé"


def test_d_refus_et_inconnu() -> None:
    assert post("/greffons/inconnu/installer")[0] == 404
    assert post("/greffons/essai", {"actif": "oui"})[0] == 400
    assert post("/greffons/essai/connecter")[0] == 400


def main() -> None:
    print("greffons — routes /greffons")
    owner_gate.reset()
    try:
        for nom, f in sorted(globals().items()):
            if nom.startswith("test_") and callable(f):
                f()
                print(f"  ✓ {nom[7:].replace('_', ' ')}")
    finally:
        SRV.shutdown()
    print("OK")


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        print(f"ÉCHEC : {exc}")
        sys.exit(1)
