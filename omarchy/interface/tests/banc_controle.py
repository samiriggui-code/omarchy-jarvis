"""Banc du check système (22/12) : la roue de l'Observatoire, de bout en bout, devant un faux Core.

La page compilée (out/) dans un Chromium à part. Le faux Core envoie les systèmes, puis les constats dans le désordre et en
retard, comme le vrai. On vérifie que la roue attend chaque constat, qu'elle se tourne à la souris, qu'un clic
détache la carte et fait pousser le détail, qu'on la jette dans l'orbe pour la confier, et que rien ne part sans un geste.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_controle.py <dossier de sortie>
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
from banc_orbe import COMPTEUR, RELEVE, Chromium, capture  # noqa: E402

NOMS = (("VIT", "Vital", "critique", ("Cœur", "Interface", "Pont local", "Cerveau", "Mémoire")), ("SEN", "Sens", "critique", ("Micro", "Anti-écho", "Voix en ligne", "Son", "Caméra")),
        ("PRO", "Protection", "critique", ("Pare-feu", "Secrets", "Portes ouvertes", "Journal des gardes")), ("RES", "Réseau", "critique", ("Appareils connectés", "Appareils inconnus", "Internet", "Filtre Pi-hole", "Centrale d'alarme")),
        ("SAT", "Satellites", "support", ("ProDesk", "Pi, salon", "Tablette", "Téléphone")), ("REL", "Relève", "redondant", ("Voix de secours", "Modèle local", "Autre cerveau", "Sauvegarde")),
        ("MAC", "Machine", "support", ("Température", "Mémoire vive", "Disque", "Services", "Noyau")), ("LIE", "Liens", "support", ("Alertes téléphone", "WhatsApp", "Maison", "Accès à distance")), ("ATE", "Atelier", "support", ("Travail en cours", "Copie sur GitHub")))
SYSTEMES = [{"c": c, "n": n, "r": r, "q": f"Rôle : {r}.", "p": [{"code": f"{c}-{i}", "n": x} for i, x in enumerate(p, 1)]} for c, n, r, p in NOMS]
TEMP = [88, 90, 93, 91, 92, 85, 82, 79, 82, 91, 81, 90, 89, 93, 91, 88, 85, 86, 86, 87, 86, 87, 84, 93]
MAL = {"MAC-1": {"v": "crit", "d": "96 °C ici", "w": "Le processeur chauffe trop.", "etapes": ["Nettoyer le ventilateur", "Refaire ce contrôle"], "q": "Trouve ce qui charge le processeur.",
                 "risque": "Moyen", "serie": {"t": "Maximum par heure, seuil à 90 °C", "d": TEMP, "u": " °C", "s": 90, "b": 50}},
       "RES-2": {"v": "warn", "d": "1 à reconnaître", "w": "Connecté sans nom clair.", "appareils": [{"cle": "abc123", "nom": "Android_X", "marque": "marque cachée"}]},
       "SAT-2": {"v": "warn", "d": "Allumé, mais Jarvis ne le voit pas", "w": "Son logiciel répond sur le réseau de la maison, mais il ne se signale plus à Jarvis depuis 31 jours.", "etapes": ["Vérifier l'adresse du Pi dans les réglages de Jarvis", "Refaire ce contrôle"], "q": "Compare l'adresse réglée du Pi et celle du réseau de la maison, puis propose la correction."}, "SEN-3": {"v": "rien", "d": "Pas pu vérifier"}}
CHEMIN = {"boites": [{"id": "f", "nom": "Profil d'énergie", "quoi": "Règle la vitesse"}, {"id": "i", "nom": "Interface 3D", "quoi": "Tourne en continu"}, {"id": "c", "nom": "Processeur", "quoi": "Chauffe"},
                     {"id": "v", "nom": "Ventilateur", "quoi": "Évacue la chaleur"}, {"id": "s", "nom": "Seuil d'alerte", "quoi": "Dépassé"}],
          "liens": [{"de": "f", "vers": "c", "mot": "pousse", "casse": False, "coupe": False}, {"de": "i", "vers": "c", "mot": "charge", "casse": False, "coupe": False},
                    {"de": "c", "vers": "v", "mot": "chaleur", "casse": False, "coupe": False}, {"de": "c", "vers": "s", "mot": "dépassé", "casse": True, "coupe": False}]}
CHEMIN_PI = {"boites": [{"id": "j", "nom": "Jarvis", "quoi": "Sur le ProDesk"}, {"id": "v", "nom": "Adresse réglée", "quoi": "Ne passe plus"}, {"id": "m", "nom": "Réseau maison", "quoi": "Fonctionne"}, {"id": "p", "nom": "Pi", "quoi": "Allumé, il répond"}],
             "liens": [{"de": "j", "vers": "v", "mot": "cherche ici", "casse": True, "coupe": False}, {"de": "v", "vers": "p", "mot": "coupé", "casse": False, "coupe": True},
                       {"de": "j", "vers": "m", "mot": "à utiliser", "casse": False, "coupe": False}, {"de": "m", "vers": "p", "mot": "répond", "casse": False, "coupe": False}]}
ESPION = "window.__dits = []; window.webkit = {messageHandlers: {jarvis: {postMessage: (m) => window.__dits.push(m)}}};"
ETAT = """(() => { const r = document.querySelector('[data-roue]'); return {mode: r?.dataset.roue || null, titre: r?.querySelector('h1')?.textContent || null,
 lignes: [...document.querySelectorAll('[data-point]')].map(b => b.dataset.point), eclat: document.querySelector('[data-detail-roue]')?.dataset.detailRoue || null, cartes: [...document.querySelectorAll('[data-carte-iso]')].filter(e => +e.style.opacity > .95).length,
 orbes: document.querySelectorAll('canvas').length, dits: window.__dits.filter(m => !m.startsWith('uistate'))}; })()"""


def constat(code: str, nom: str) -> dict:
    return {"code": code, "n": nom, "v": "ok", "d": "Tout va bien", "w": "", "etapes": [], "q": "", "risque": "", "serie": None, "appareils": [], **MAL.get(code, {})}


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

    def etat() -> dict:
        return c.js(ETAT) or {}

    def attendre(cond: str, secondes: float = 40) -> bool:
        t = time.time()
        while time.time() - t < secondes:
            if c.js(cond):
                return True
            time.sleep(0.1)
        return False

    def dire(phase: str, **d: object) -> None:
        core.send({"t": "media", "kind": "controle_etat", "phase": phase, **d})

    def souris(genre: str, x: float, y: float) -> None:
        c.appel("Input.dispatchMouseEvent", {"type": genre, "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1})

    def cliquer(texte: str) -> bool:
        return bool(c.js(f"(() => {{ const b = [...document.querySelectorAll('button')].find(b => b.textContent.includes({json.dumps(texte)})); if (b) b.click(); return !!b; }})()"))

    try:
        c.appel("Page.enable")
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": ESPION})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(1.5)
        verifier(cliquer("OBSERVATOIRE") and cliquer("Check"), "l'Observatoire s'ouvre, avec son onglet Check")
        time.sleep(1)
        verifier(cliquer("Lancer le check") and "graphe:controle" in etat()["dits"], "le bouton demande le check au Core", etat())

        dire("debut", quand=time.time(), systemes=SYSTEMES)
        tous = [constat(p["code"], p["n"]) for s in SYSTEMES for p in s["p"]]
        retard = next(x for x in tous if x["code"] == "VIT-3")
        for x in reversed([x for x in tous if x is not retard]):   # dans le désordre
            dire("points", points=[x])
        time.sleep(1.4)
        capture(c, None, sortie / "1-naissance.png")
        time.sleep(4)
        e = etat()
        verifier(e["mode"] == "check" and e["lignes"] == ["VIT-1", "VIT-2"], "la roue attend un constat en retard, sans rien inventer", e["lignes"])
        dire("points", points=[retard])
        attendre("document.querySelectorAll('[data-point]').length >= 17")
        capture(c, None, sortie / "2-check.png")
        dire("fin", erreurs=[8, 5, 33, 7, 5, 3, 1, 3, 2, 2, 3, 6, 7, 15, 8, 7, 2, 2, 2, 2, 2, 3, 2, 4], duree=8.0)
        verifier(attendre("document.querySelector('[data-roue]')?.dataset.roue === 'libre'"), "le check va au bout")
        time.sleep(3)
        e = etat()
        capture(c, None, sortie / "3-roue.png")
        verifier(e["titre"] == "1 panne à régler" and e["lignes"] == ["MAC-1", "RES-2", "SAT-2", "SEN-3"], "à regarder : le critique d'abord, puis le reste", e)
        verifier(e["orbes"] == 1, "une seule scène 3D à la fois", e["orbes"])
        c.js(COMPTEUR)
        time.sleep(3)
        images = c.js("(() => { let n = 0; return new Promise(r => { const t = performance.now(); (function b() { n++; performance.now() - t < 2000 ? requestAnimationFrame(b) : r(Math.round(n / 2)); })(); }); })()")
        print("  images/s de la page :", images, flush=True)

        souris("mousePressed", 900, 300)
        for i in range(12):
            souris("mouseMoved", 900, 300 + i * 14)
            time.sleep(0.016)
        souris("mouseReleased", 900, 454)
        time.sleep(3)
        verifier(etat()["eclat"] is None, "tirer la roue la fait tourner, sans rien ouvrir")
        c.js("document.querySelector('[data-point=\"MAC-1\"]').click()")
        time.sleep(3)
        c.js("document.querySelector('[data-point=\"MAC-1\"]').click()")
        time.sleep(0.35)
        capture(c, None, sortie / "4-eclatement.png")
        e = etat()
        verifier(e["eclat"] == "MAC-1" and "graphe:controle chemin MAC-1" in e["dits"], "un clic détache la carte et demande le chemin de la panne", e)
        core.send({"t": "media", "kind": "controle_chemin", "code": "MAC-1", **CHEMIN})
        time.sleep(3)
        capture(c, None, sortie / "5-detail.png")
        verifier(etat()["cartes"] == 8, "le détail pousse : le constat, cinq maillons, la tâche, Jarvis", etat())
        verifier(c.js("""(() => { const r = [...document.querySelectorAll('[data-carte-iso]')].map(e => e.getBoundingClientRect());
          return r.every((a, i) => a.left > 0 && a.right < innerWidth && a.bottom < innerHeight && r.every((b, j) => i === j || a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top)); })()"""), "les cartes ne se couvrent pas et tiennent à l'écran")
        noms = c.js("""[...document.querySelectorAll('[data-eventail]')].filter(e => e.style.display !== 'none' && +e.style.opacity > .5).map(e => { const r = e.getBoundingClientRect(); return [e.dataset.eventail, r.left, r.right, r.top, r.bottom]; })""")
        gauche = c.js("Math.min(...[...document.querySelectorAll('[data-carte-iso]')].map(e => e.getBoundingClientRect().left))")
        verifier(len(noms) >= 9 and all(n[2] < 960 - 170 for n in noms) and all(b[3] >= a[4] - 6 for a, b in zip(sorted(noms, key=lambda n: n[3]), sorted(noms, key=lambda n: n[3])[1:])),
                 "l'éventail : les noms se lisent le long de l'arc, sans se couvrir", (len(noms), max(n[2] for n in noms), gauche))
        a = c.js("(() => { const b = document.querySelector('[data-carte-iso=\"b-v\"]').getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()")
        souris("mousePressed", *a)
        for i in range(8):
            souris("mouseMoved", a[0] + i * 6, a[1] - i * 7)
            time.sleep(0.02)
        souris("mouseReleased", a[0] + 42, a[1] - 49)
        time.sleep(1)
        b = c.js("(() => { const b = document.querySelector('[data-carte-iso=\"b-v\"]').getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; })()")
        verifier(abs(b[0] - a[0] - 42) < 8 and abs(b[1] - a[1] + 49) < 8, "une carte se déplace à la main", (a, b))
        c.js("document.querySelector('.ro-rond').click()")
        time.sleep(0.6)
        verifier(c.js("document.querySelector('.tache').textContent.includes('Refaire ce contrôle')"), "une étape à la fois")

        c.appel("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": 1700, "y": 950, "deltaX": 0, "deltaY": 60})   # hors des cartes : la molette passe au problème suivant
        time.sleep(0.8)
        c.js("document.querySelector('[data-roue] canvas').dispatchEvent(new WheelEvent('wheel', {deltaY: 60, cancelable: true}))") if etat()["eclat"] == "MAC-1" else None
        time.sleep(0.6)
        for code in ("SEN-3", "RES-2", "SAT-2"):
            core.send({"t": "media", "kind": "controle_chemin", "code": code, **CHEMIN_PI})
        time.sleep(2.6)
        capture(c, None, sortie / "6-suivant.png")
        verifier(etat()["eclat"] not in (None, "MAC-1"), "la molette passe au problème suivant sans refermer", etat()["eclat"])
        dire("ordre", ordre="fermer")
        time.sleep(2)
        verifier(etat()["eclat"] is None, "à la voix : retour à la roue")
        dire("ordre", ordre="ouvrir", code="RES-2")
        time.sleep(1)
        verifier(etat()["eclat"] == "RES-2", "à la voix : ouvrir un point par son nom", etat()["eclat"])
        dire("ordre", ordre="fermer")
        time.sleep(1.5)
        for _ in range(2):
            c.js("document.querySelector('[data-point=\"SAT-2\"]').click()")
            time.sleep(2.6)
        verifier(etat()["eclat"] == "SAT-2", "la liste ouvre un point", etat())
        verifier(not [d for d in etat()["dits"] if d.startswith("ask:")], "rien ne part à Jarvis sans un geste")
        o = c.js("(() => { const x = document.querySelector('.ro-cible'); return [+x.getAttribute('cx'), +x.getAttribute('cy')]; })()")
        carte = c.js("(() => { const r = document.querySelector('.ro-iso g[data-fil] circle').getBoundingClientRect(); return [r.x - 130, r.y]; })()")
        souris("mousePressed", *carte)
        for i in range(26):
            k = (i + 1) / 26
            souris("mouseMoved", carte[0] + (o[0] - carte[0]) * k, carte[1] + (o[1] - carte[1]) * k)
            time.sleep(0.03)
            if i == 21:
                capture(c, None, sortie / "7-jeter.png")
        verifier(c.js("document.querySelector('[data-roue]').dataset.glisse") == "pres", "l'orbe sent la carte arriver")
        souris("mouseReleased", *o)
        time.sleep(0.35)
        capture(c, None, sortie / "8-avale.png")
        time.sleep(2.2)
        e = etat()
        verifier([d for d in e["dits"] if d.startswith("ask:")] == ["ask:Compare l'adresse réglée du Pi et celle du réseau de la maison, puis propose la correction."] and e["eclat"] is None, "jetée dans l'orbe : la demande part une fois, telle qu'écrite", e)
        core.send({"t": "state", "state": "thinking"})
        time.sleep(1.5)
        capture(c, None, sortie / "9-confie.png")
        core.send({"t": "state", "state": "idle"})
        dire("points", points=[{**constat("MAC-1", "Température"), "v": "ok", "d": "71 °C"}, {**constat("SAT-2", "Pi, salon"), "v": "ok", "d": "Connecté à Jarvis"}])
        time.sleep(2)
        e = etat()
        verifier(e["lignes"] == ["RES-2", "SEN-3"] and e["titre"] == "1 point à surveiller", "ce qui est réglé sort de la liste et rentre dans l'anneau", e)
        c.js("document.documentElement.dataset.theme = 'light'")
        time.sleep(1)
        capture(c, None, sortie / "10-clair.png")
        c.js("delete document.documentElement.dataset.theme")
        verifier(cliquer("◉ JARVIS"), "retour à Jarvis")
        time.sleep(1.5)
        verifier(c.js("document.querySelectorAll('[data-orbe] canvas').length === 1 && !document.querySelector('[data-roue]')"), "l'orbe de Jarvis revient")
    finally:
        c.fermer()
        web.shutdown()
    print("OK" if not erreurs else f"{len(erreurs)} ÉCHEC(S)", flush=True)
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
