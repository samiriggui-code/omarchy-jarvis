"""Les références exactes des appareils : le modèle demandé à l'appareil, et la fiche qu'il désigne.

    cd core && .venv/bin/python -m jarvis_core.tests references

De vrais petits serveurs locaux jouent le téléviseur et l'écran ; aucun appareil de la maison n'est joint.
"""
from __future__ import annotations

import http.server
import os
import socket
import sys
import tempfile
import threading
import tomllib
from pathlib import Path

FAILS: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK ' if ok else 'ÉCHEC'} {label}" + (f" ({detail})" if detail and not ok else ""))
    if not ok:
        FAILS.append(label)


def declarees() -> None:
    from jarvis_core.modules.maison.appareils import bibliotheque as B

    with tempfile.TemporaryDirectory() as d:
        os.environ["HOME"] = d
        check("sans fichier local : rien", B.declaree("mon iPad") is None)
        f = Path(d) / ".config/jarvis/references_appareils.toml"
        f.parent.mkdir(parents=True)
        f.write_text('"Mon iPad " = "apple_ipad_10"\n"Autre" = "fiche_qui_n_existe_pas"\n', encoding="utf-8")
        r = B.declaree("mon ipad")
        check("la référence donnée par le propriétaire désigne la fiche, exacte", r and r["fiche"]["id"] == "apple_ipad_10" and r["certitude"] == "exacte")
        check("nom exact seulement, jamais une ressemblance", B.declaree("mon ipad 2") is None and B.declaree("") is None)
        check("une fiche inconnue est ignorée", B.declaree("autre") is None)
        f.write_text("cassé = = ", encoding="utf-8")
        check("un fichier illisible ne casse rien", B.declaree("mon ipad") is None)


def mes_appareils() -> None:
    """Un appareil déclaré reste là, absent ou non, et garde le nom et la fiche donnés."""
    from jarvis_core.modules.maison.appareils import inventaire as I

    with tempfile.TemporaryDirectory() as d:
        os.environ["HOME"] = d
        vu = I._nouveau("lan:1", "serie-123", "Réseau", "")
        check("sans fichier local : rien ne change", I._declarer([vu]) == [] and vu["nom"] == "serie-123")
        f = Path(d) / ".config/jarvis/mes_appareils.toml"
        f.parent.mkdir(parents=True)
        f.write_text('[[appareil]]\nnom = "Caméra"\nfiche = "ezviz_h6c_2k"\nreseau = ["Serie-123"]\npiece = "Salon"\n[[appareil]]\nnom = "Téléphone"\nfiche = "iphone_13_pro_max"\nreseau = ["mon tel"]\n'
                     '[[appareil]]\nnom = "Webcam"\nfiche = "lg_an_vc500"\nusb = "introuvable-ici"\n', encoding="utf-8")
        absents = I._declarer([vu])
        check("celui qu'on voit prend son nom, sa pièce et sa fiche", (vu["nom"], vu["piece"], vu["_id"]["fiche"]["id"]) == ("Caméra", "Salon", "ezviz_h6c_2k"))
        check("les autres restent dans la maison, absents", [(a["nom"], a["present"]) for a in absents] == [("Téléphone", False), ("Webcam", False)])
        check("jamais par ressemblance", [a["nom"] for a in I._declarer([I._nouveau("lan:2", "serie-1234", "", "")])][0] == "Caméra")


def principal() -> None:
    declarees()
    mes_appareils()
    from jarvis_core.modules.maison.appareils import bibliotheque as B
    from jarvis_core.modules.maison.reseau import decouverte as D

    class Sony(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<root><device><modelName>KDL-40EX521</modelName></device></root>")

        def log_message(self, *a: object) -> None:
            pass

    web = http.server.HTTPServer(("127.0.0.1", 0), Sony)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    D.PORT_DMR_SONY = web.server_address[1]
    check("le modèle lu sur un téléviseur Sony", D.modele_materiel("127.0.0.1", "Sony Corporation") == "KDL-40EX521")

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()
    D.PORT_MDC = srv.getsockname()[1]
    recues: list[bytes] = []

    def ecran() -> None:
        c, _ = srv.accept()
        recues.append(c.recv(50))
        c.sendall(bytes.fromhex("aaff0007418a") + b"DM55E" + b"\x11")
        c.close()
    threading.Thread(target=ecran, daemon=True).start()
    check("le modèle lu sur un écran Samsung par MDC", D.modele_materiel("127.0.0.1", "Samsung Electronics Co.,Ltd") == "DM55E")
    check("la trame est la lecture 0x8A, sans autre effet", recues == [bytes.fromhex("aa8a00008a")], str(recues))
    srv.close()
    check("port fermé : rien, sans erreur", D.modele_materiel("127.0.0.1", "Samsung Electronics Co.,Ltd") == "")
    check("un autre fabricant n'est pas interrogé", D.modele_materiel("127.0.0.1", "Apple, Inc.") == "")

    def fiche(**preuves: object) -> dict:
        r = B.identifier(preuves, "")
        return {"id": r["fiche"]["id"], "certitude": r["certitude"]} if r else {}
    check("KDL-40EX521 : sa fiche, exacte, pas celle des Bravia Android", fiche(mdns_modeles={"KDL-40EX521"}, nom_reseau="bravia1234", fabricant_reseau="Sony Corporation", type_reseau="television") ==
          {"id": "sony_kdl_40ex521", "certitude": "exacte"})
    check("DM55E : sa fiche, exacte", fiche(mdns_modeles={"DM55E"}, fabricant_reseau="Samsung Electronics Co.,Ltd") == {"id": "samsung_ecran_mdc", "certitude": "exacte"})
    check("le nom d'usine suffit pour le Note20, même mal typé par la box", fiche(nom_reseau="Galaxy-Note20-5G ", type_reseau="tablet") ==
          {"id": "samsung_galaxy_note20_5g", "certitude": "forte"})
    check("l'aspirateur Tineco a sa fiche, pas celle de la puce Espressif", fiche(nom_reseau="Tineco ", fabricant_reseau="Espressif Inc.", type_reseau="workstation") ==
          {"id": "tineco", "certitude": "forte"})
    check("… et il est rangé dans l'électroménager", B.fiches().get("tineco", {}).get("categorie") == "electromenager")
    check("la fiche de ce téléviseur ne promet aucune commande à distance", all(a.get("voie") != "ha" for a in B.fiches()["sony_kdl_40ex521"]["action"]))
    for f in sorted(B.DOSSIER.glob("*/*.toml")):
        d = tomllib.loads(f.read_text(encoding="utf-8"))
        if d.get("id", f.stem) != f.stem or d.get("famille", f.parent.name) != f.parent.name:
            check(f"{f.name} bien rangée", False)
    web.shutdown()


if __name__ == "__main__":
    principal()
    print("échecs :", FAILS) if FAILS else print("OK")
    sys.exit(1 if FAILS else 0)
