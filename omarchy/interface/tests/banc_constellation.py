"""Banc de l'interface en constellation (essai du 22/12, components/hud/Constellation.tsx) : les vraies fenêtres du mode démo,
envoyées par un faux Core. Elles naissent de l'orbe, ne se couvrent pas, se déplacent, se rangent en les jetant dans l'orbe.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_constellation.py <dossier de sortie>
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
from banc_orbe import Chromium, capture  # noqa: E402

BOITES = """[...document.querySelectorAll('.co-carte')].filter(e => !e.dataset.cachee && +e.style.opacity > .9).map(e => { const r = e.getBoundingClientRect(); return [e.dataset.panel, r.left, r.top, r.right, r.bottom]; })"""


MAILS = {"kind": "mail", "title": "Vos mails", "n": 1, "rows": [{"uid": 1, "lu": False, "de": "Claire Martin", "objet": "Le devis est prêt, il manque votre signature", "date": "9 h 12"}, {"uid": 2, "lu": False, "de": "École", "objet": "Réunion de janvier : trois créneaux au choix", "date": "8 h 40"},
         {"uid": 3, "lu": True, "de": "Librairie du Port", "objet": "Votre commande vous attend", "date": "hier"}, {"uid": 4, "lu": True, "de": "Paul Durand", "objet": "Photos de la randonnée", "date": "hier"}]}
AGENDA = {"kind": "agenda", "n": 2, "events": [{"quand": "10 h 30", "quoi": "Point avec Claire", "ou": "Visio"}, {"quand": "14 h", "quoi": "Atelier du mardi", "ou": "Salle 2"}, {"quand": "18 h 15", "quoi": "Courses", "ou": ""}]}
CHIFFRES = {"kind": "display", "n": 3, "title": "Consommation", "subtitle": "de la maison, cette semaine", "mode": "add", "panels": [
    {"type": "chart", "title": "Électricité", "subtitle": "kWh par jour", "kind": "bar", "labels": ["L", "M", "M", "J", "V", "S", "D"], "series": [{"name": "kWh", "values": [9, 11, 8, 12, 10, 15, 14]}]}]}


LARGE_AUTO = {"kind": "diagram", "name": "atelier", "title": "L'atelier", "briques": 12, "connexions": 18}
ORBE = """(() => { const r = document.querySelector('[data-orbe-boite]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width * .34, innerHeight]; })()"""


def gestion(c, core, sortie: Path, verifier, libres, souris, tour) -> None:
    """Une fiche large fait descendre l'orbe ; Jarvis situe, replie, pose, met devant ou derrière, range et revient (22/12)."""
    def ordre(op: str, ident: str, **plus: object) -> None:
        core.send({"t": "media", "kind": "ui_layout", "op": op, "id": ident, **plus})
        time.sleep(3.2)   # le rythme choisi par samir : plus lent, l'état arrive une fois la fiche posée

    def etat(ident: str) -> dict:
        return next((f for f in (c.js("window.__etat") or {}).get("fenetres", []) if f["id"] == ident), {})

    def couvre(b: list, o: list) -> bool:
        return any(x[1] < o[0] + o[2] and x[3] > o[0] - o[2] and x[2] < o[1] + o[2] and x[4] > o[1] - o[2] for x in b)

    b, o = c.js(BOITES), c.js(ORBE)
    grande = max(b, key=lambda x: x[3] - x[1])[0]
    verifier(o[1] > o[3] * 0.8 and not couvre(b, o), "une fiche large : l'orbe est en bas, petite, et rien ne la couvre", (b, o))
    verifier(libres(b), "les autres fiches se rangent à côté de la large", b)
    verifier((c.js("window.__etat") or {}).get("orbe") == "en bas, petite" and etat(grande).get("agrandie"), "Jarvis sait que l'orbe est en bas et quelle fiche est large", etat(grande))
    capture(c, None, sortie / "8-large.png")
    ordre("derriere", grande)
    capture(c, None, sortie / "9-derriere.png")
    z = c.js("Object.fromEntries([...document.querySelectorAll('.co-carte')].map(e => [e.dataset.panel, +e.style.zIndex]))")
    verifier(all(z[grande] < v for k, v in z.items() if k != grande) and etat(grande).get("plan") == "derriere", "derrière : la large passe sous les autres, et Jarvis le sait", (z, etat(grande)))
    ordre("devant", grande)
    z = c.js("Object.fromEntries([...document.querySelectorAll('.co-carte')].map(e => [e.dataset.panel, +e.style.zIndex]))")
    verifier(z[grande] == max(z.values()) and etat(grande).get("plan") == "devant", "devant : elle revient par-dessus", (z, etat(grande)))
    ordre("reduire", grande)
    o = c.js(ORBE)
    verifier(abs(o[1] - o[3] / 2) < 3, "la fiche large remise à sa place : l'orbe remonte au centre", o)
    petite = c.js(BOITES)[0]
    ordre("replier", petite[0])
    h = next(x for x in c.js(BOITES) if x[0] == petite[0])
    verifier(h[4] - h[2] < 70 and etat(petite[0]).get("repliee"), "repliée : il ne reste que son titre, à sa place", h)
    capture(c, None, sortie / "10-repliee.png")
    c.js(f"(() => {{ const e = document.querySelector('[data-panel=\"{petite[0]}\"] .co-tete'), r = e.getBoundingClientRect(); window.__p = [r.left + 40, r.top + 18]; }})()")
    p = c.js("window.__p")
    souris("mousePressed", *p)
    souris("mouseReleased", *p)
    time.sleep(1.2)
    h = next(x for x in c.js(BOITES) if x[0] == petite[0])
    verifier(h[4] - h[2] > 100, "un clic sur son titre la déplie", h)
    for ou, test in (("gauche haut", lambda f: f["ou"].startswith("gauche")), ("droite bas", lambda f: f["ou"].startswith("droite"))):
        ordre("poser", petite[0], ou=ou)
        verifier(etat(petite[0]).get("visible") and test(etat(petite[0])), f"posée « {ou} »", etat(petite[0]))
    verifier(libres(c.js(BOITES)), "après ces déplacements, rien ne se couvre", c.js(BOITES))
    ordre("ranger", petite[0])
    verifier(petite[0] not in [x[0] for x in c.js(BOITES)], "rangée à la demande")
    ordre("devant", petite[0])
    verifier(etat(petite[0]).get("visible"), "« reviens sur cette fiche » : elle sort du rangement", etat(petite[0]))
    tour("Montre le plan de l'atelier.", LARGE_AUTO, "Voici le plan, avec ses douze briques.")
    time.sleep(3)
    b, o = c.js(BOITES), c.js(ORBE)
    capture(c, None, sortie / "11-large-seule.png")
    verifier(o[1] > o[3] * 0.8 and not couvre(b, o) and libres(b), "une fiche large d'elle-même fait descendre l'orbe, sans rien demander", (b, o))
    # La timeline du bord gauche : elle s'ouvre à l'approche ; un clic revient sur une fiche fermée.
    ordre("fermer", petite[0])
    r = c.js("(() => { const r = document.querySelector('[data-timeline]').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()")
    verifier(r and 44 <= r[2] < 60, "au repos, la timeline est assez large pour être visée, et tient dans la marge", r)
    c.appel("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 12, "y": r[1] + r[3] - 30})
    time.sleep(1.2)
    capture(c, None, sortie / "11b-timeline.png")
    sel = f"[data-moment=\"{petite[0]}\"]"
    verifier("fermée" in str(c.js(f"document.querySelector('{sel}')?.innerText")), "elle montre les fiches de l'heure, même fermées", c.js("document.querySelector('.tl-liste')?.innerText"))
    p = c.js(f"(() => {{ const r = document.querySelector('{sel}').getBoundingClientRect(); return [r.left + 60, r.top + 20]; }})()")
    for x in (40, 80, p[0]):
        c.appel("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": p[1]})
        time.sleep(0.1)
    souris("mousePressed", *p)
    souris("mouseReleased", *p)
    time.sleep(2.2)
    verifier(etat(petite[0]).get("visible"), "un clic dans la timeline ramène la fiche fermée", etat(petite[0]))
    c.appel("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 900, "y": 130})

    # Une vraie application (cadre data-trou) : sa fenêtre suit sa fiche, et s'écarte quand la fiche est repliée ou en retrait.
    trou = lambda: (c.js("(window.__trous || []).at(-1)") or "")  # noqa: E731
    tour("Ouvre les fichiers.", {"kind": "appli", "id": "fichiers", "nom": "Fichiers", "adresse": "0xabc", "detail": "", "couleur": "#34d399"}, "Voici vos fichiers.")
    time.sleep(3)
    capture(c, None, sortie / "11c-appli.png")
    verifier(trou().startswith("trou:0xabc:") and ":-6000" not in trou(), "une application a sa place dans la constellation", trou())
    for op, dehors in (("replier", True), ("deplier", False), ("derriere", True), ("devant", False)):
        ordre(op, "md-appli-fichiers")
        verifier((":-6000" in trou()) == dehors, f"{op} : la vraie fenêtre {'attend hors de l’écran' if dehors else 'revient à sa place'}", trou())
    ordre("fermer", "md-appli-fichiers")
    verifier(trou() == "trou:0xabc:off", "fermée : la fenêtre est rendue au bureau", trou())
    core.send({"t": "media", **LARGE_AUTO})
    time.sleep(3)
    cote = c.js("(() => { const r = document.querySelector('[data-orbe-boite]').getBoundingClientRect(); return Math.abs(r.width - r.height); })()")
    verifier(cote < 0.1, "en bas, l'orbe est réduite d'un bloc : elle reste ronde", cote)
    for w, h in ((1366, 768), (1024, 768), (2560, 1440)):
        c.appel("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
        time.sleep(2.5)
        b, o = c.js(BOITES), c.js(ORBE)
        capture(c, None, sortie / f"12-{w}x{h}.png")
        verifier(libres(b) and not couvre(b, o) and all(x[1] >= 0 and x[3] <= w for x in b), f"en {w}×{h} : rien ne se couvre ni ne dépasse", (b, o))
    c.appel("Emulation.clearDeviceMetricsOverride")
    time.sleep(1)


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

    def tour(question: str, fenetre: dict, reponse: str) -> None:
        core.send({"t": "text", "role": "user", "text": question, "who": ""})
        core.send({"t": "state", "state": "thinking"})
        time.sleep(0.3)
        core.send({"t": "media", **fenetre})
        core.send({"t": "text", "role": "jarvis", "text": reponse})
        core.send({"t": "state", "state": "speaking"})

    def libres(b: list) -> bool:
        return all(x is y or x[3] <= y[1] or y[3] <= x[1] or x[4] <= y[2] or y[4] <= x[2] for x in b for y in b)

    def souris(genre: str, x: float, y: float) -> None:
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1})

    def tirer(sel: str, x: float, y: float) -> None:
        a = c.js(f"(() => {{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left + 40, r.top + 20]; }})()")
        souris("mousePressed", *a)
        for i in range(1, 17):
            souris("mouseMoved", a[0] + (x - a[0]) * i / 16, a[1] + (y - a[1]) * i / 16)
            time.sleep(0.02)

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.webkit = { messageHandlers: { jarvis: { postMessage: (m) => { if (String(m).startsWith('etat:')) window.__etat = JSON.parse(m.slice(5)); if (String(m).startsWith('trou:')) (window.__trous ||= []).push(String(m)); } } } };"})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)
        tour("J'ai des mails ?", MAILS, "Deux mails attendent une réponse.")
        time.sleep(0.5)
        capture(c, None, sortie / "1-nait.png")
        time.sleep(3)
        b = c.js(BOITES) or []
        capture(c, None, sortie / "2-une.png")
        verifier(len(b) == 1, "une demande : une carte", b)
        tour("Et mon programme ?", AGENDA, "Trois rendez-vous, le premier à dix heures trente.")
        time.sleep(0.6)
        # Une demande qui ouvre plusieurs fenêtres les garde ensemble ; celle d'avant est rangée (22/12).
        core.send({"t": "media", **MAILS})
        core.send({"t": "media", **CHIFFRES})
        time.sleep(4)
        b = c.js(BOITES) or []
        capture(c, None, sortie / "3-plusieurs.png")
        orbe = c.js("(() => { const r = document.querySelector('.co-cible').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width / 2 / .8]; })()")
        verifier(len(b) >= 3 and libres(b), "les cartes ne se couvrent pas", b)
        verifier(all(x[3] < orbe[0] - orbe[2] or x[1] > orbe[0] + orbe[2] for x in b), "l'orbe et ses jauges restent dégagées", (b, orbe))
        fixes = c.js("[...document.querySelectorAll('.co-carte.nette')].length")
        verifier(fixes == len(b), "posées, les cartes sont nettes (pixels entiers)", fixes)

        ident = b[0][0]
        sel = f'[data-panel="{ident}"] .co-tete'
        tirer(sel, b[0][1] + 120, b[0][2] + 90)
        souris("mouseReleased", b[0][1] + 120, b[0][2] + 90)
        time.sleep(1.5)
        n = next(x for x in c.js(BOITES) if x[0] == ident)
        verifier(abs(n[1] - b[0][1] - 80) < 4 and abs(n[2] - b[0][2] - 70) < 4, "une carte se pose où on veut", (b[0], n))
        tirer(sel, orbe[0], orbe[1])
        time.sleep(0.5)
        capture(c, None, sortie / "4-jeter.png")
        verifier(c.js("document.querySelector('.co').dataset.glisse") == "pres", "l'orbe sent la carte arriver")
        souris("mouseReleased", orbe[0], orbe[1])
        time.sleep(2)
        capture(c, None, sortie / "5-rangee.png")
        verifier(ident not in [x[0] for x in c.js(BOITES)] and c.js("document.body.innerText.length") > 0, "jetée dans l'orbe : elle est rangée")
        c.js("document.querySelector('.co-tete [data-acte=taille]').click()")
        time.sleep(1.8)
        capture(c, None, sortie / "6-grande.png")
        verifier(max(x[3] - x[1] for x in c.js(BOITES)) > 900, "agrandir une carte")
        gestion(c, core, sortie, verifier, libres, souris, tour)
        c.js("document.querySelector('[data-essai]').click()")
        time.sleep(1.2)
        verifier(c.js("!document.querySelector('[data-constellation]') && document.querySelectorAll('[data-panel]').length > 0"), "le bouton ramène l'interface habituelle, avec les mêmes fenêtres")
        capture(c, None, sortie / "7-habituelle.png")
    finally:
        c.fermer()
        web.shutdown()
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
