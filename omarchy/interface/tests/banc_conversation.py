"""Banc de la conversation (22/12) : les sous-titres sous l'orbe (Paroles.tsx) et la fenêtre « Écrire à Jarvis ».

La page compilée (out/) dans un Chromium à part, devant un faux Core. Vérifie que la demande et la réponse ne s'affichent
qu'une fois, qu'elles s'effacent au repos, que le chat ouvert les remplace et contient ce qui s'est dit avant lui.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_conversation.py <dossier de sortie>
"""
from __future__ import annotations

import functools
import http.server
import json
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_orbe import Chromium, attendre, capture  # noqa: E402

DEMANDE = "Quelle heure est-il à Dubaï ?"
REPONSE = "Il est midi passé de quatre minutes à Dubaï, trois heures de plus qu'ici."
LONGUE = ("Voici le point de ce matin. Deux mails attendent une réponse, dont un de la comptable. Le ProDesk a chauffé cette nuit, "
          "il est redescendu à quatre-vingts degrés. Le chauffage du salon est réglé sur dix-neuf. Rien d'autre ne presse, "
          "et votre premier rendez-vous est à quatorze heures.")
VU = """(t) => [...document.querySelectorAll('body *')].filter(e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.includes(t))
  && e.checkVisibility({opacityProperty: true, visibilityProperty: true})).length"""
CLIC = """(s) => { const e = document.querySelector(s); if (e) e.click(); return !!e; }"""


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs = FauxCore(), []
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()

    def vus(texte: str) -> int:
        return int(c.js(f"({VU})({json.dumps(texte)})") or 0)

    def verifier(cond: bool, msg: str) -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, flush=True)
        if not cond:
            erreurs.append(msg)

    def etat(e: str, secondes: float = 0.0) -> None:
        core.send({"t": "state", "state": e})
        attendre(core, e, secondes)

    def dire(role: str, texte: str) -> None:
        core.send({"t": "text", "role": role, "text": texte, "who": "Samir" if role == "user" else ""})

    try:
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        dire("user", DEMANDE)
        etat("thinking", 1.5)
        capture(c, None, sortie / "1-demande.png")
        verifier(vus(DEMANDE) == 1, "la demande ne s'affiche qu'une fois")
        dire("jarvis", REPONSE)
        etat("speaking", 2.0)
        capture(c, None, sortie / "2-reponse.png")
        verifier(vus(REPONSE) == 1, "la réponse s'affiche pendant qu'il parle, une seule fois")
        etat("idle", 15.0)
        capture(c, None, sortie / "3-repos.png")
        verifier(vus(DEMANDE) == 0 and vus(REPONSE) == 0, "au repos, les sous-titres s'effacent")
        dire("user", "Fais-moi le point de la journée.")
        etat("thinking", 0.6)
        dire("jarvis", LONGUE)
        etat("speaking", 1.5)
        capture(c, None, sortie / "4-longue.png")
        c.js(f"({CLIC})('[data-paroles]')")
        time.sleep(0.4)
        verifier(not c.js("!!document.querySelector('textarea')"), "un clic sur les sous-titres n'ouvre pas le chat")
        verifier(bool(c.js(f"({CLIC})('[aria-label^=\"Écrire à Jarvis\"]')")), "un clic sur l'orbe ouvre le chat")
        time.sleep(1)
        capture(c, None, sortie / "5-chat.png")
        verifier(vus(LONGUE) == 1 and not c.js("!!document.querySelector('[data-paroles]')"), "chat ouvert : la réponse n'est que dans le chat")
        verifier(bool(c.js("(() => { const t = document.querySelector('textarea').parentElement.parentElement.getBoundingClientRect(), "
                           "o = document.querySelector('[data-orbe]').getBoundingClientRect(); return t.left > o.right || t.right < o.left; })()")),
                 "la conversation ne couvre pas l'orbe")
        verifier(vus(DEMANDE) == 1 and vus(REPONSE) == 1, "le chat garde ce qui s'est dit avant son ouverture")
    finally:
        c.fermer()
        web.shutdown()
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
