"""Banc des vues de famille (components/familles) : entrer dans chacune par la roue, la voir se former, agir dedans, en sortir.

    cd omarchy/interface && npx next build && /usr/bin/python3 tests/banc_familles.py <dossier de sortie> [famille…]

JARVIS_BANC_VUES=<fichier.json> : de vraies données, lues par le Core et gardées hors du dépôt ; sinon, des exemples.
"""
from __future__ import annotations

import datetime as dt
import functools
import http.server
import json
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from banc import OUT, FauxCore  # noqa: E402
from banc_mondes import GENS, PAGES, RECHERCHE, apercus, espion  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

J, T = dt.datetime.now().replace(minute=0, second=0, microsecond=0), int(time.time())
APP = [{"id": f"x{i}", "nom": n, "type": t, "la": la, "etat": "allumé" if la else "éteint", "degres": d, "consigne": 19 if d else None, "photo": ""} for i, (n, t, la, d) in enumerate((("Télé", "tv", True, None), ("Radiateur", "radiateur", True, 18.4), ("Lampe", "lampe", False, None)))]
VUES = {
    "agenda": {"evenements": [{"quand": J.replace(hour=h).isoformat(), "quoi": q, "ou": "", "journee": False} for h, q in ((9, "Chantier"), (14, "Visite"), (18, "École"))] + [{"quand": (J + dt.timedelta(days=2)).isoformat(), "quoi": "Dentiste", "ou": "Centre", "journee": False}]},
    "mails": {"lettres": [{"cle": str(i), "de": n, "quand": "22/12 16:01"} for i, n in enumerate(("Marie", "La mairie", "Marie", "Banque", "Le garage"))]},
    "memoire": {"branches": [{"nom": n, "dates": [T - 86400 * ((i * 37) % 70) for i in range(k)]} for n, k in (("Notes", 90), ("Contacts", 15), ("Échanges", 10), ("Projets", 8), ("Tâches", 1))]},
    "ecole": {"enfants": [{"cle": k, "nom": n, "classe": c, "periode": 3, "vacances": True, "matieres": [{"nom": m, "notions": [f"Une notion de {m}, numéro {i}" for i in range(q)]} for m, q in (("français", 8), ("mathématiques", 7), ("histoire", 4), ("sciences", 5))], "justes": 12, "fausses": 3, "a_revoir": 3} for k, n, c in (("a", "Alba", "CM2"), ("b", "Lina", "CE2"))]},
    "maison": {"pieces": [{"nom": n, "appareils": [{**a, "id": f"{n}{a['id']}"} for a in APP]} for n in ("Salon", "Cuisine", "Chambre", "Bureau", "Maison")]},
    "cinema": {"titres": [{"nom": f"Film {i}", "detail": "2024", "genre": "commencé" if i % 2 else "ajouté", "episode": "", "affiche": "", "vu": 30 if i % 2 else 0} for i in range(8)], "ecrans": [{"cle": "salon", "nom": "Télé du salon"}, {"cle": "chambre", "nom": "Télé de la chambre"}]},
    "camera": {"objets": [], "vide": "Montrez un objet à la caméra."},
    "projets": {"depots": [{"nom": f"projet-{i}", "quand": T - i * i * 86400, "dernier": "Un changement qui dit ce qu'il fait", "branche": "main", "rythme": 60 >> i, "modifies": i % 3} for i in range(10)], "total": 31},
    "atelier": {"applis": [{"nom": n, "pieces": p, "conteneurs": c, "total": c + 2, "extras": [], "manque": []} for n, p, c in (("boutique", ["API", "Site", "Tâches"], 3), ("planning", ["Serveur"], 8), ("vitrine", ["Site"], 0))]},
    "automatisations": {"circuits": [{"cle": str(i), "nom": n, "quand": q, "action": a, "ou": "ecran", "actif": True, "prochaine": T + 40000, "derniere": 0, "issue": ""} for i, (n, q, a) in enumerate((("Météo du matin", "chaque jour à 8 h", "« Donne-moi la météo du jour »"), ("Revue du lundi", "le lundi à 8 h 30", "« Fais le point sur mes dépôts »")))]},
    "securite": {"menaces": [{"cle": "1", "titre": "Un service exposé", "cible": "serveur", "etat": "confirmee", "confiance": 85}, {"cle": "2", "titre": "Une version ancienne", "cible": "télé", "etat": "analyse", "confiance": 60}], "machines": [{"nom": n, "debit": d, "connue": n != "Appareil inconnu"} for n, d in (("serveur", 64000), ("tablette", 18000), ("télé", 900), ("téléphone", 4600), ("Appareil inconnu", 4100))], "compteurs": {}},
    "sante": {"modele": "Machine d'essai", "cpu": "Core i5", "coeurs": 4, "ram_libre": 10, "ram": 23, "disque_libre": 70, "disque": 236, "ventilateur": None, "allume_depuis": T - 200000, "reserves": [{"nom": "Claude, aujourd'hui", "reste": 55}, {"nom": "Claude, cette semaine", "reste": 84}]},
}
SYS = {"t": "sys", "cpu": 38, "cores": [30, 40, 50, 32], "mem": 57, "mem_total": 23, "temp": 74, "rx": 1000, "tx": 500, "disk": 70, "load": 1.2, "uptime": 200000, "top": None}
# Dans chaque vue : ce qu'on touche, et ce qui doit être à l'écran ensuite.
GESTES = {"agenda": ("d2", "mid"), "mails": ("l1", "page"), "ecole": ("m1", "notions"), "maison": ("p0", "l0"), "agents": ("a0", "parler"), "personas": ("p2", "passe"), "projets": ("n3", "point"), "atelier": ("l1", "ps"), "securite": ("t0", "d"), "sante": ("demonte", "e0"), "web": ("s1", "ouvrir"), "cinema": ("f2", "v0"), "automatisations": ("l1", "f1")}


def main() -> None:
    sortie, vraies = Path(sys.argv[1]), os.environ.get("JARVIS_BANC_VUES")
    sortie.mkdir(parents=True, exist_ok=True)
    msgs = {k: {"objets": [], "vue": v} for k, v in VUES.items()} | {"agents": {"objets": GENS}, "personas": {"objets": [{**g, "etat": "", "texte": "Un personnage d'essai.", "action": "dire:Bonjour"} for g in GENS]}}
    if vraies:
        msgs |= json.loads(Path(vraies).read_text(encoding="utf-8"))
    core, erreurs = FauxCore(), []
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(type("Muet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(OUT)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    c = Chromium()

    def verifier(cond: object, msg: str, detail: object = "") -> None:
        print("  OK   " if cond else "  ÉCHEC", msg, "" if cond else detail, flush=True)
        if not cond:
            erreurs.append(msg)

    def attendre(js: str, s: float = 8) -> bool:
        t = time.time()
        while time.time() - t < s:
            if c.js(js):
                return True
            time.sleep(0.1)
        return False

    try:
        c.appel("Page.enable")
        espion(c)
        c.appel("Page.addScriptToEvaluateOnNewDocument", {"source": "window.__e = []; addEventListener('error', (e) => __e.push(e.message)); const ce = console.error; console.error = (...a) => { __e.push(a.map(String).join(' ').slice(0, 900)); ce(...a); };"})
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        attendre("!!document.querySelector('[data-orbe] canvas')", 20)
        time.sleep(1.5)
        core.send(SYS)
        for f in sys.argv[2:] or ["agenda", "mails", "memoire", "ecole", "maison", "web", "cinema", "camera", "agents", "personas", "projets", "atelier", "automatisations", "securite", "sante"]:
            c.js("window.__dits = []; document.querySelector('[data-explorer]').getAttribute('aria-pressed') === 'true' || document.querySelector('[data-explorer]').click()")
            attendre("document.querySelectorAll('.dp-mots[data-role=famille]').length > 10")
            time.sleep(1.6)
            c.js(f"document.querySelector('[data-corps=\"{f}\"] .dp-prise').click()")
            time.sleep(0.25)
            if f != "web":
                verifier(any(d == f"graphe:monde {f}" for d in c.js("window.__dits")), f"{f} : la page demande au Core", c.js("window.__dits"))
                core.send({"t": "media", "kind": "monde_etat", "source": f, **msgs[f]})
            else:
                core.send({"t": "tool", "name": "WebSearch", "label": "nouveautés"})
                time.sleep(0.3)
                core.send({"t": "result", "name": "WebSearch", "text": RECHERCHE})
                time.sleep(0.4)
                apercus(core)
            attendre("!!document.querySelector('.fv-toile')", 4)
            time.sleep(1.35)
            capture(c, None, sortie / f"{f}-1.png")
            attendre("document.querySelector('.fv')?.dataset.pret === '1'")
            for _ in range(3):
                core.send({**SYS, "cpu": 30 + _ * 12, "temp": 70 + _ * 3})
                time.sleep(0.6)
            capture(c, None, sortie / f"{f}-2.png")
            debord = c.js("[...document.querySelectorAll('.fv-m')].filter(e => +e.style.opacity > .5 && !e.classList.contains('fv-plaque') && !e.classList.contains('fv-visage')).map(e => { const r = e.getBoundingClientRect(); return [e.dataset.mot, Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)]; }).filter(r => r[1] < 6 || r[2] < 60 || r[3] > innerWidth - 6 || r[4] > innerHeight - 60)")
            verifier(not debord, f"{f} : tous les mots tiennent à l'écran", debord)
            if f in GESTES and c.js(f"!!document.querySelector('[data-mot=\"{GESTES[f][0]}\"]')"):
                touche, vu = GESTES[f]
                c.js(f"document.querySelector('[data-mot=\"{touche}\"]').click()")
                time.sleep(2.2)
                capture(c, None, sortie / f"{f}-3.png")
                verifier(c.js(f"+(document.querySelector('[data-mot=\"{vu}\"]')?.style.opacity || 0) > .5"), f"{f} : toucher « {touche} » montre « {vu} »")
            ips = c.js("new Promise(r => { let n = 0, t = performance.now(); const f = () => { n++; performance.now() - t < 1000 ? requestAnimationFrame(f) : r(n); }; f(); })")
            print(f"         {f} : {ips} images par seconde")
            c.js("document.querySelector('[data-explorer]').click()") if f == "sante" else c.js("document.querySelector('[aria-label=\"Revenir à Jarvis\"]').click()")
            time.sleep(0.38)
            capture(c, None, sortie / f"{f}-4.png")
            verifier(attendre("!document.querySelector('.fv')", 3), f"{f} : aspirée, la vue a rendu la place")
            verifier(not c.js("window.__e.length"), f"{f} : aucune erreur dans la page", c.js("window.__e.splice(0)"))
    finally:
        c.fermer()
        web.shutdown()
    print("tout est bon" if not erreurs else f"{len(erreurs)} échec(s)")
    sys.exit(bool(erreurs))


if __name__ == "__main__":
    main()
