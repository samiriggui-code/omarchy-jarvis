"""Smoke test — ce qui entre seul dans le graphe : mails, appels WhatsApp, missions. Faux serveur IMAP, fichier jetable.

    python -m jarvis_core.tests graphe_sources
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[5]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.brain import evenements, missions  # noqa: E402
from jarvis_core.connexions.mail import client  # noqa: E402
from jarvis_core.modules.communication.messages import whatsapp_tools  # noqa: E402
from jarvis_core.modules.memoire.graphe import sources, stockage  # noqa: E402
from jarvis_core.socle.registre import modules  # noqa: E402

MOI = "moi@exemple.fr"
BOITE: dict[int, str] = {}
VALIDITE = [7]
OUVERTURES: list[tuple[str, bool]] = []


class FauxImap:
    def __init__(self, hote: str, timeout: float | None = None) -> None: ...
    def login(self, u: str, p: str) -> None: ...
    def logout(self) -> None: ...

    def select(self, boite: str, readonly: bool = False) -> None:
        OUVERTURES.append((boite, readonly))

    def response(self, cle: str) -> tuple[str, list[bytes]]:
        return cle, [str({"UIDVALIDITY": VALIDITE[0], "UIDNEXT": max(BOITE, default=0) + 1}[cle]).encode()]

    def uid(self, ordre: str, *a: object) -> tuple[str, list]:
        if ordre == "search":
            debut, fin = (int(x) for x in str(a[-1]).split(":"))
            return "OK", [" ".join(str(u) for u in sorted(BOITE) if debut <= u <= fin).encode()]
        assert "PEEK" in str(a[1]), "le mail serait marqué comme lu"
        return "OK", [(b"", BOITE[int(a[0])].encode())]


def mail(uid: int, de: str, objet: str, plus: str = "") -> None:
    BOITE[uid] = f"From: {de}\r\nSubject: {objet}\r\nDate: Sun, 13 Dec 2026 10:00:00 +0100\r\n{plus}\r\n"


def check(label: str, ok: object, detail: object = "") -> None:
    print(("  ✓ " if ok else "  ✗ ") + label)
    assert ok, (label, detail)


def ids() -> set[str]:
    return {n["id"] for n in stockage.lire()["noeuds"]}


async def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    stockage.BASE, evenements.JOURNAL = tmp / "graphe.sqlite3", tmp / "evenements.jsonl"
    os.environ.update(JARVIS_GMAIL_USER=MOI, JARVIS_GMAIL_APP_PASSWORD="x")
    client.imaplib = SimpleNamespace(IMAP4_SSL=FauxImap)
    modules.actif = lambda i: actif[0]
    actif = [True]

    print("— un fichier d'avant (sans la colonne auto) s'ouvre")
    c = sqlite3.connect(stockage.BASE)
    c.execute("CREATE TABLE noeud (id TEXT PRIMARY KEY, type TEXT NOT NULL, titre TEXT NOT NULL, sous_titre TEXT NOT NULL, "
              "resume TEXT NOT NULL, quand TEXT NOT NULL, x REAL, y REAL, cree REAL NOT NULL, maj REAL NOT NULL)")
    c.execute("INSERT INTO noeud VALUES ('email:3','email','Posée par Jarvis','','','',NULL,NULL,0,0)")
    c.commit()
    c.close()
    check("la carte est là, et n'est pas automatique", stockage.carte("email:3")["auto"] == 0)

    print("— les mails")
    mail(1, "Ancien <vieux@exemple.fr>", "Du passé")
    mail(2, "Autre <autre@exemple.fr>", "Du passé aussi")
    check("première relève : le passé n'entre pas", sources.relever() == 0 and ids() == {"email:3"})
    check("rien de neuf : rien", sources.relever() == 0)
    mail(3, "Claire Martin <claire@exemple.fr>", "Réécrit ?")
    mail(4, "=?utf-8?q?Claire_Martin?= <claire@exemple.fr>", "=?utf-8?q?R=C3=A9union?=")
    mail(5, "Boutique <contact@boutique.fr>", "Soldes", "List-Unsubscribe: <https://exemple.fr>\r\n")
    mail(6, "Banque <no-reply@banque.fr>", "Relevé")
    mail(7, "Banque <ne_pas_repondre@banque.fr>", "Relevé")
    mail(8, f"Moi <{MOI}>", "Note à moi-même")
    mail(9, "Robot <robot@exemple.fr>", "Absence", "Auto-Submitted: auto-replied\r\n")
    mail(10, "sans-nom@exemple.fr", "")
    n = sources.relever()
    check("seules les personnes entrent", n == 3 and ids() == {"email:3", "email:4", "email:10", "contact:claire-martin",
                                                              "contact:sans-nom-exemple-fr"}, (n, ids()))
    e = stockage.carte("email:4")
    check("objet décodé, date, auteur", (e["titre"], e["sous_titre"], e["quand"]) == ("Réunion", "Claire Martin", "13/12 10:00"), e)
    check("la carte faite par Jarvis n'est pas récrite", stockage.carte("email:3")["titre"] == "Posée par Jarvis")
    check("relié à la personne", {"de": "contact:claire-martin", "vers": "email:4", "relation": "a écrit"} in stockage.lire()["liens"])
    check("boîte ouverte en lecture seule", set(OUVERTURES) == {("INBOX", True)}, OUVERTURES)
    stockage.retirer(["email:4"])
    sources.relever()
    check("une carte retirée ne revient pas", "email:4" not in ids())
    VALIDITE[0] = 8
    mail(11, "Claire Martin <claire@exemple.fr>", "Après")
    check("boîte renumérotée : on repart d'ici", sources.relever() == 0 and "email:11" not in ids())

    print("— les appels et les missions, par le vrai bus")
    evenements.abonner(sources.sur_evenement)
    await whatsapp_tools._call_mode(True)
    await whatsapp_tools._call_mode(False)
    await asyncio.sleep(0.2)
    check("un appel jamais parti ne laisse rien", not any(i.startswith("appel:") for i in ids()))
    debut = time.time() - 720
    whatsapp_tools._call["appel"] = {"contact": "Claire Martin", "video": True, "debut": debut}
    await whatsapp_tools._call_mode(False)
    await whatsapp_tools._call_mode(False)
    await asyncio.sleep(0.3)
    a = stockage.carte(f"appel:whatsapp-{int(debut)}")
    check("l'appel fini fait une carte", a and a["titre"] == "Appel vidéo à Claire Martin" and "12 min" in a["sous_titre"], a)
    check("relié à la même personne que ses mails", {"de": a["id"], "vers": "contact:claire-martin", "relation": "avec"} in stockage.lire()["liens"])
    check("le nom n'est pas dans le journal des évènements", "Claire" not in evenements.JOURNAL.read_text())

    missions.afficher = missions.voix_disponible = missions._ntfy = missions.tracer = lambda *_: False
    m = missions.Mission(id="m1", titre="Comparer les NAS", consigne="", etat=missions.TERMINEE, resultat="Le 4 baies.",
                         dossier=str(Path.home() / "Projects/essai"))
    await missions.notifier(m)
    await asyncio.sleep(0.3)
    c2 = stockage.carte("evenement:mission-m1")
    check("la mission finie fait une carte, reliée à son projet", c2 and c2["resume"] == "Le 4 baies." and "projet:essai" in ids(), c2)
    check("chaque fin de mission est connue", {missions.TERMINEE, missions.ECHOUEE, missions.ARRETEE} == set(sources.MISSIONS))

    actif[0] = False
    await missions.notifier(missions.Mission(id="m2", titre="Autre", consigne="", etat=missions.TERMINEE))
    await asyncio.sleep(0.2)
    check("module coupé : rien n'entre", "evenement:mission-m2" not in ids())

    print("— l'oubli")
    stockage.placer("contact:claire-martin", 1, 2)
    with stockage._base() as b:
        b.execute("UPDATE noeud SET maj=0")
    stockage.oublier()
    check("les automatiques partent ; celles de Jarvis et celles déplacées restent", ids() == {"email:3", "contact:claire-martin"}, ids())
    print("tout est vert")


if __name__ == "__main__":
    asyncio.run(main())
