"""Banc des mondes de la constellation (Deploiement.tsx, Monde.tsx) : la vue d'ensemble, puis entrer dans une source, passer à une autre.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_mondes.py <dossier de sortie>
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
from banc_constellation import AGENDA, ORBE  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

PIXEL = "data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='600' height='300'><defs><linearGradient id='g' x2='1' y2='1'><stop stop-color='%23{}'/><stop offset='1' stop-color='%23{}'/></linearGradient></defs><rect width='600' height='300' fill='url(%23g)'/></svg>"
MAISON = {"pieces": [{"nom": n, "appareils": [{"id": f"{n}{i}", "nom": a, "type": t, "la": True, "etat": "allumé", "degres": d, "consigne": 19 if d else None, "photo": ""} for i, (a, t, d) in enumerate((("Télé", "tv", None), ("Radiateur", "radiateur", 18.4)))]} for n in ("Salon", "Cuisine", "Chambre", "Bureau")]}
PAGES = [("Ce qui change en janvier", "https://www.exemple.fr/janvier", "page", ("1f6feb", "7a2eeb")), ("Le salon de Las Vegas en images", "https://photos.exemple.org/salon", "image", ("ff941f", "f2246b")), ("Dix minutes pour tout comprendre", "https://www.youtube.com/watch?v=abc", "video", ("34d399", "1f6feb")), ("Le guide complet des nouveautés", "https://guide.exemple.net/nouveautes", "page", None)]
RECHERCHE = 'Web search results for query: "nouveautés"\n\nLinks: ' + json.dumps([{"title": t, "url": u} for t, u, *_ in PAGES], ensure_ascii=False)
GENS = [{"cle": c, "genre": "personne", "nom": n, "etat": e, "actif": e == "prêt", "image": f"/experts/{c}.png"} for c, n, e in (("assistant", "Assistant", "prêt"), ("dev", "Développeur", "prêt"), ("informatique", "Informatique", "prêt"), ("veille", "Veille", "prêt"), ("compta", "Comptabilité", "coupé"), ("design", "Design", "coupé"), ("contenu", "Contenu", "coupé"), ("juridique", "Juridique", "coupé"), ("seo", "Référencement", "coupé"), ("vente", "Vente", "coupé"))]
FORMES = "[...document.querySelectorAll('.dp-mots:not([data-part])')].map(e => [e.dataset.corps, e.dataset.role, +e.style.opacity])"
# Ce qu'une vue de famille montre (components/familles) : ses mots visibles, hors le titre.
CARTES = "[...document.querySelectorAll('.fv-m')].filter(e => +e.style.opacity > .4 && e.dataset.mot !== 'titre').map(e => { const r = e.getBoundingClientRect(); return [e.dataset.mot, r.left, r.top, r.right, r.bottom]; })"


def espion(c) -> None:
    c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__dits = []; window.webkit = { messageHandlers: { jarvis: { postMessage: (m) => window.__dits.push(String(m)) } } };"})


def repondre(core, source: str) -> None:
    core.send({"t": "media", "kind": "monde_etat", "source": source, **({"objets": [], "vue": MAISON} if source == "maison" else {"objets": GENS})})


def apercus(core) -> None:
    for t, u, g, k in PAGES:
        core.send({"t": "media", "kind": "monde_etat", "source": "web", "url": u, "apercu": {"titre": t, "genre": g, "site": u.split("/")[2].removeprefix("www."), "texte": "Ce que la page dit d'elle-même, en deux lignes au plus, pour savoir si elle vaut le détour.", "image": PIXEL.format(*k) if k else ""}})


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

    def libres(b: list) -> bool:
        return all(x is y or x[3] <= y[1] or y[3] <= x[1] or x[4] <= y[2] or y[4] <= x[2] for x in b for y in b)

    def roles() -> dict:
        return {k: r for k, r, _ in c.js(FORMES)}

    def ouvrir(cle: str) -> None:
        c.js(f"document.querySelector('[data-corps=\"{cle}\"] .dp-prise').click()")

    try:
        c.appel("Page.enable")
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        c.js("document.querySelector('[data-explorer]').click()")
        time.sleep(0.9)
        capture(c, None, sortie / "1-familles-naissent.png")
        time.sleep(4)
        capture(c, None, sortie / "2-familles.png")
        r = roles()
        verifier(len(r) == 16 and set(r.values()) == {"famille"}, "la vue d'ensemble : les seize grandes familles", r)
        noms = c.js("[...document.querySelectorAll('.dp-mots')].filter(e => +e.style.opacity > .5).map(e => { const r = e.querySelector('h3').getBoundingClientRect(), l = document.createRange(); l.selectNodeContents(e.querySelector('h3')); const q = l.getBoundingClientRect(); return [e.dataset.corps, q.left, q.top, q.right, q.bottom]; })")
        verifier(len(noms) >= 5 and libres(noms) and all(x[4] < c.js("innerHeight") - 4 for x in noms), "devant, les noms se lisent sans se toucher", noms)
        devant = "[...document.querySelectorAll('.dp-mots[data-role=famille]')].sort((a, b) => b.style.zIndex - a.style.zIndex)[0].dataset.corps"
        ou = "new DOMMatrix(getComputedStyle(document.querySelector('[data-corps=agenda]')).transform).e"
        x0 = c.js(ou)
        time.sleep(1.5)
        verifier(abs(c.js(ou) - x0) > 40, "les familles gravitent d'elles-mêmes autour de l'orbe", (x0, c.js(ou)))
        qui = c.js("(() => { const e = document.querySelector('.dp-mots[data-devant] .dp-prise') || document.querySelector('[data-corps=mails] .dp-prise'), r = e.getBoundingClientRect(); return [e.parentElement.dataset.corps, r.x + r.width / 2, r.y + r.height / 2]; })()")
        c.appel("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": qui[1], "y": qui[2]})
        time.sleep(1.4)
        ici = ou.replace("agenda", qui[0])
        x0 = c.js(ici)
        time.sleep(1)
        verifier(abs(c.js(ici) - x0) < 6, "la main sur une famille : elle s'arrête", (x0, c.js(ici)))
        avant = c.js(devant)
        for genre, x in (("mousePressed", 700), ("mouseMoved", 820), ("mouseMoved", 940), ("mouseMoved", 1060)):
            c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": 900, "button": "left", "buttons": 1, "clickCount": 1})
            time.sleep(0.05)
        capture(c, None, sortie / "2b-roue-tourne.png")
        c.appel("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": 1060, "y": 900, "button": "left", "buttons": 0, "clickCount": 1})
        time.sleep(3)
        verifier(c.js(devant) and c.js(devant) != avant, "la roue tourne à la main", (avant, c.js(devant)))
        avant = c.js(devant)
        c.appel("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 700, "y": 900, "deltaX": 0, "deltaY": 100})
        time.sleep(1.8)
        verifier(c.js(devant) and c.js(devant) != avant, "la molette passe à la suivante", (avant, c.js(devant)))
        c.js("window.__n = 0; window.__t = performance.now(); (function g() { window.__n++; requestAnimationFrame(g); })()")
        time.sleep(2.5)
        ips = round(c.js("window.__n / (performance.now() - window.__t) * 1000"))
        verifier(ips >= 45, f"fluide : {ips} images par seconde avec seize formes", ips)

        verifier([x["son"] for x in c.js("window.__jarvisSons || []")][:1] == ["familles"], "la vue d'ensemble a son accord", c.js("window.__jarvisSons"))
        ouvrir("maison")
        time.sleep(0.3)
        repondre(core, "maison")
        time.sleep(0.5)
        capture(c, None, sortie / "3-maison-arrive.png")
        time.sleep(3.6)
        capture(c, None, sortie / "4-maison.png")
        r, b, o = roles(), c.js(CARTES), c.js(ORBE)
        verifier(r.get("maison") == "centre" and o[1] > o[3] * 0.8, "la maison a pris la place de l'orbe, qui est en bas", (r, o))
        verifier("graphe:monde maison" in c.js("window.__dits"), "la page demande la maison au Core", c.js("window.__dits"))
        verifier(len([x for x in b if x[0].startswith("p")]) == 4 and libres(b), "ses quatre pièces sont ouvertes, leurs noms ne se couvrent pas", b)
        larg = c.js("innerWidth")
        verifier(all(x[1] >= 20 and x[3] <= larg - 10 and x[2] > 90 for x in b), "ils tiennent dans l'écran", b)

        sons = [x["son"] for x in c.js("window.__jarvisSons")]
        verifier("aspirer" in sons and "centre" in sons and sons.count("familles") >= 2, "l'aspiration, l'arrivée au centre et l'ouverture de la vue s'entendent", sons)
        core.send({"t": "text", "role": "user", "text": "Cherche ce qui change en janvier.", "who": ""})
        core.send({"t": "state", "state": "thinking"})
        time.sleep(0.2)
        core.send({"t": "tool", "name": "WebSearch", "detail": "nouveautés de janvier"})
        time.sleep(0.8)
        capture(c, None, sortie / "5-aspiration.png")
        time.sleep(0.9)
        capture(c, None, sortie / "6-devient-web.png")
        core.send({"t": "result", "name": "WebSearch", "text": RECHERCHE})
        time.sleep(0.5)
        apercus(core)
        core.send({"t": "text", "role": "jarvis", "text": "Quatre pages intéressantes. La vidéo résume tout en dix minutes."})
        core.send({"t": "state", "state": "speaking"})
        time.sleep(4)
        capture(c, None, sortie / "7-web.png")
        r, b = roles(), c.js(CARTES)
        verifier(r == {"web": "centre"}, "on passe au web : la maison laisse sa place, le globe est au centre", r)
        verifier(c.js("document.querySelectorAll('.mn-carte').length") == 4, "les quatre pages ont leur fenêtre", b)
        verifier(sum("graphe:monde apercu https://" in m for m in c.js("window.__dits")) == 4, "un aperçu demandé par page, une seule fois", c.js("window.__dits"))
        verifier(c.js("document.querySelectorAll('.mn-carte img').length") == 3 and c.js("[...document.querySelectorAll('.mn-carte small')].filter(e => e.textContent.startsWith('Vidéo')).length") == 1, "images et vidéo reconnues")
        c.js("document.querySelector('.mn-carte').click()")
        time.sleep(0.3)
        verifier(any(m.startswith("graphe:monde ouvrir https://") for m in c.js("window.__dits")), "un clic ouvre la vraie page")
        core.send({"t": "state", "state": "idle"})
        time.sleep(0.4)
        c.js("document.querySelector('[aria-label=\"Revenir à Jarvis\"]').click()")
        time.sleep(3.4)
        verifier(not roles(), "l'orbe reprend sa place", roles())
        c.js("document.querySelector('[data-explorer]').click()")
        time.sleep(3.4)
        verifier(set(roles().values()) == {"famille"} and len(roles()) == 16, "la constellation se rouvre", roles())
        core.send({"t": "state", "state": "speaking"})
        ouvrir("maison")
        time.sleep(2.5)
        c.js("window.__dits.length = 0; document.querySelector('[aria-label=\"Revenir à Jarvis\"]').click()")
        time.sleep(3.4)
        verifier("orb" not in c.js("window.__dits") and not c.js("!!document.querySelector('textarea')") and set(roles().values()) == {"famille"}, "revenir pendant qu'il parle : ni interrompu, ni chat ouvert", c.js("window.__dits"))
        core.send({"t": "state", "state": "idle"})
        ouvrir("personas")
        time.sleep(0.3)
        repondre(core, "personas")
        time.sleep(5.4)
        capture(c, None, sortie / "8-agents.png")
        b = c.js(CARTES)
        verifier(len([x for x in b if x[0].startswith("p")]) == 10, "les personnages, avec leur visage", b)
        for w, hh in ((1366, 768), (2560, 1440)):
            c.appel("Emulation.setDeviceMetricsOverride", {"width": w, "height": hh, "deviceScaleFactor": 1, "mobile": False})
            time.sleep(2)
            b = c.js(CARTES)
            capture(c, None, sortie / f"9-{w}.png")
            verifier(b and all(x[1] >= 0 and x[3] <= w for x in b), f"en {w}×{hh} aussi", b)
        c.appel("Emulation.clearDeviceMetricsOverride")
        c.js("document.querySelector('[data-sons]').click()")
        n = c.js("window.__jarvisSons.length")
        core.send({"t": "media", **AGENDA})
        time.sleep(3.5)
        verifier(c.js("window.__jarvisSons.length") == n, "coupés : plus aucun son")
        verifier(not c.js("document.querySelector('[data-deploiement]')") and c.js("document.querySelectorAll('.co-carte').length") > 0, "une nouvelle fiche arrive : le monde se referme et lui laisse la place", roles())
        o = c.js(ORBE)
        verifier(abs(o[1] - o[3] / 2) < 3, "l'orbe est revenue au centre", o)
    finally:
        c.fermer()
        web.shutdown()
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
