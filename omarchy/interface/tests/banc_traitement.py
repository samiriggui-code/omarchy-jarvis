"""Banc du travail de Jarvis en constellation (components/hud/Deploiement.tsx, matiere.ts) : la matière de l'orbe
devient ce qu'il consulte, sur tout l'écran, puis y retourne.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_traitement.py <dossier de sortie>
"""
from __future__ import annotations

import functools
import http.server
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
from banc import OUT, FauxCore  # noqa: E402
from banc_constellation import AGENDA, LARGE_AUTO  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

CORPS = "[...document.querySelectorAll('.dp-mots:not([data-part])')].map(e => e.dataset.corps)"
# La boîte d'un corps : sa forme (au-dessus des mots) et ses mots.
BOITES = """[...document.querySelectorAll('.dp-mots:not([data-part])')].map(e => { const m = new DOMMatrix(getComputedStyle(e).transform), t = [...e.children].map(x => x.getBoundingClientRect()).filter(r => r.height); const r = Math.max(...t.map(q => q.right - q.left)) / 2; return [e.dataset.corps, m.e - Math.min(r, 150), m.f - (e.hasAttribute('data-petit') ? 40 : 235) * innerHeight / 1080, m.e + Math.min(r, 150), Math.max(...t.map(q => q.bottom))]; })"""
DETAILS = {"web_search": "nouveautés de janvier", "house_devices": "salon et bureau", "github_status": "ce qui attend", "gmail": "SECRET-MAIL"}
SEL = "[data-deploiement]"
REPONSES = {"web_search": "Trois lancements prévus en janvier.\nLe salon ouvre le 6 à Las Vegas.\nUne mise à jour majeure est annoncée.", "house_devices": '{"allumes": ["Télé du salon", "Lampe du bureau"], "chauffage": 19}', "github_status": '[{"titre": "Deux demandes à relire"}, {"titre": "Tests au vert"}]', "network_scan": '{"appareils": 23, "nouveaux": 0}', "system_monitor": '{"processeur": "31 %", "memoire": "11 Go sur 23"}', "agenda": "SECRET-AGENDA"}


def main() -> None:
    sortie = Path(sys.argv[1])
    sortie.mkdir(parents=True, exist_ok=True)
    core, erreurs = FauxCore(), []
    h = functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT))
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    def outil(nom: str) -> None:
        core.send({"t": "tool", "name": f"mcp__jarvis__{nom}", "detail": DETAILS.get(nom, "")})
        time.sleep(0.25)

    def resultat(nom: str) -> None:
        core.send({"t": "result", "name": f"mcp__jarvis__{nom}", "text": REPONSES.get(nom, "")})

    def separes() -> bool:
        b = c.js(BOITES) or []
        return all(x[0] == y[0] or x[3] <= y[1] + 2 or y[3] <= x[1] + 2 or x[4] <= y[2] or y[4] <= x[2] for x in b for y in b)

    def demande(texte: str) -> None:
        core.send({"t": "text", "role": "user", "text": texte, "who": ""})
        core.send({"t": "state", "state": "thinking"})
        time.sleep(0.3)

    try:
        c.appel("Page.enable")
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        verifier(not c.js("!!document.querySelector('[data-deploiement]')"), "au repos : rien autour de l'orbe")
        demande("Prépare ma journée : le programme, la maison et les nouvelles.")
        outil("agenda")
        capture(c, None, sortie / "1-sort.png")
        time.sleep(0.25)
        capture(c, None, sortie / "1b-traverse.png")
        for n in ("house_devices", "web_search", "web_search", "github_status", "gmail"):
            outil(n)
        time.sleep(1.8)
        vus = c.js(CORPS)
        capture(c, None, sortie / "2-cherche.png")
        verifier(len(vus) == 5 and len(vus) == len(set(vus)), "chaque source consultée prend forme, une seule par source", vus)
        noms = c.js("document.body.innerText")          # la première au centre, les autres en rang près de l'orbe (22/12)
        verifier(all(n in noms for n in ("Agenda", "Recherche web", "Maison", "GitHub", "Mails")) and "Cerveau" not in noms, "chacune porte son vrai nom", noms)
        verifier("SECRET" not in noms, "jamais le contenu des mails", noms)
        b = c.js(BOITES)
        verifier(separes(), "elles ne se couvrent pas, mots compris", b)
        verifier(b[0][0] == "agenda" and b[0][2] < c.js("innerHeight") / 2 and all(x[2] > c.js("innerHeight") * 0.7 for x in b[1:]), "la première demandée est au centre, les autres attendent en rang", b)
        resultat("house_devices")
        resultat("web_search")
        time.sleep(0.7)
        capture(c, None, sortie / "3-trouve.png")
        frise = c.js("document.body.innerText")
        verifier("Agenda…" in frise and "Maison…" not in frise, "la ligne du temps dit ce qui est trouvé et ce qui est encore cherché", frise)
        c.js("window.__n = 0; window.__t = performance.now(); (function g() { window.__n++; requestAnimationFrame(g); })()")
        time.sleep(2.5)
        print("  images par seconde, cinq formes :", round(c.js("window.__n / (performance.now() - window.__t) * 1000")), flush=True)
        for n in ("agenda", "web_search", "github_status", "gmail"):
            resultat(n)
        core.send({"t": "media", **AGENDA})
        core.send({"t": "text", "role": "jarvis", "text": "Trois rendez-vous, et rien d'urgent."})
        core.send({"t": "state", "state": "speaking"})
        time.sleep(2.2)
        capture(c, None, sortie / "3b-repond.png")
        verifier(separes(), "une fiche naît : les formes lui laissent la place", c.js(BOITES))
        core.send({"t": "state", "state": "idle"})
        time.sleep(4.4)
        capture(c, None, sortie / "3c-retour.png")
        time.sleep(3)
        verifier(c.js("document.querySelectorAll('[data-panel]').length") > 0 and "Trois rendez-vous" in c.js("document.body.innerText"), "le tour fini, la fiche et le résumé restent à l'écran")
        core.send({"t": "state", "state": "idle"})

        core.send({"t": "expert", "etat": "debut", "cid": "e1", "id": "dev", "nom": "Développeur", "metier": "Développement", "mission": "Relire la page d'accueil et corriger le menu sur téléphone"})
        core.send({"t": "expert", "etat": "debut", "cid": "e2", "id": "veille", "nom": "Veille", "metier": "Veille", "mission": "Trouver ce qui change en janvier"})
        time.sleep(1.5)
        capture(c, None, sortie / "4-experts.png")
        verifier({"x-e1", "x-e2"} <= set(c.js(CORPS)) and separes(), "les experts restent dehors tant qu'ils travaillent, même si Jarvis se tait", c.js(BOITES))
        core.send({"t": "expert", "etat": "fin", "cid": "e1", "ok": True})
        time.sleep(3)
        verifier("x-e1" not in c.js(CORPS) and "x-e2" in c.js(CORPS), "un expert qui a fini rentre", c.js(CORPS))
        demande("Montre le plan de l'atelier.")
        core.send({"t": "media", **LARGE_AUTO})
        for n in ("house_devices", "web_search", "github_status"):
            outil(n)
        time.sleep(1.6)
        capture(c, None, sortie / "5-orbe-en-bas.png")
        bas = c.js(BOITES)
        carte = c.js("(() => { const r = document.querySelector('.co-carte[data-grand]').getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })()")
        verifier(separes() and all(b[3] < carte[0] or b[1] > carte[2] or b[2] > carte[3] - 8 for b in bas), "orbe en bas : les formes prennent la place libre, sans toucher la fiche", (carte, bas))
        core.send({"t": "expert", "etat": "fin", "cid": "e2", "ok": True})
        core.send({"t": "state", "state": "idle"})   # aucun résultat reçu : la fin du tour suffit
        time.sleep(7)
        verifier(not c.js("!!document.querySelector('[data-deploiement]')"), "le tour fini, plus rien ne reste dehors", c.js(CORPS))
        c.js("document.querySelector('[data-essai]').click()")
        demande("Encore.")
        outil("web_search")
        time.sleep(0.5)
        verifier(not c.js("!!document.querySelector('[data-deploiement]')"), "l'interface habituelle ne change pas")
    finally:
        c.fermer()
        web.shutdown()
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
