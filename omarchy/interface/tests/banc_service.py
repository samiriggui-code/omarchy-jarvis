"""Banc du 22/12 : le déroulé d'une demande. L'icône de la famille prend la place de l'orbe, les fenêtres en sortent, la timeline des infos et
le résumé s'affichent ; pareil pour le web, l'agenda et une demande à plusieurs familles.

    cd omarchy/interface && npx next build && JARVIS_BANC_CDP=9533 /usr/bin/python3 tests/banc_service.py <dossier de sortie>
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
from banc_constellation import AGENDA, BOITES, MAILS  # noqa: E402
from banc_mondes import espion  # noqa: E402
from banc_orbe import Chromium, capture  # noqa: E402

PAGES = [("Le télescope livre sa première carte", "https://www.exemple-sciences.fr/a", "2026-12-18"), ("Ce que la mission a vu", "https://journal.exemple.fr/b", "2026-12-21T09:30:00"),
         ("Lancement : le récit", "https://espace.exemple.fr/c", "2026-11-02"), ("Questions et réponses", "https://faq.exemple.fr/d", ""), ("Les images en grand", "https://photos.exemple.fr/e", "2026-12-20")]
RESUME = "La mission a livré sa première carte le 18 décembre. Elle couvre un tiers du ciel et confirme les mesures du mois dernier. Les images en haute définition sont parues le 20, et la prochaine carte est attendue au printemps."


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

    def dire(t: str) -> None:
        core.send({"t": "text", "role": "user", "text": t})
        core.send({"t": "state", "state": "thinking"})
        time.sleep(0.5)

    def outil(nom: str, detail: str = "") -> None:
        core.send({"t": "tool", "name": nom, "detail": detail})

    def rendu(nom: str, texte: str) -> None:
        core.send({"t": "result", "name": nom, "text": texte})

    def repondre(t: str) -> None:
        core.send({"t": "text", "role": "jarvis", "text": t})
        core.send({"t": "state", "state": "speaking"})

    centre = lambda: c.js("""(() => { const e = document.querySelector('[data-role=centre]'), b = document.querySelector('[data-orbe-boite]').getBoundingClientRect();
        return { cle: e?.dataset.corps || null, x: e ? e.getBoundingClientRect().left : 0, orbe: b.top + b.height / 2, l: innerWidth, h: innerHeight }; })()""")  # noqa: E731
    couvre = """(() => { const R = (s) => [...document.querySelectorAll(s)].map(e => e.getBoundingClientRect()).filter(r => r.width && r.right > 0), S = [...R('.sv-resume'), ...R('.sv-infos'), ...R('.sv-question')], C = [...R('.mn-carte'), ...R('.co-carte:not([data-cachee])')], out = [];
        const t = (a, b) => a.left < b.right - 2 && a.right > b.left + 2 && a.top < b.bottom - 2 && a.bottom > b.top + 2; const T = [...S, ...C]; T.forEach((a, i) => T.forEach((b, j) => { if (j > i && t(a, b)) out.push([i, j]); })); return out; })()"""

    try:
        c.appel("Page.enable")
        espion(c)
        c.appel("Page.navigate", {"url": f"http://127.0.0.1:{web.server_address[1]}/?ws={core.port}&scene=vivante"})
        t = time.time()
        while (not core.client or not c.js("!!document.querySelector('[data-orbe] canvas')")) and time.time() - t < 20:
            time.sleep(0.2)
        time.sleep(2)

        # Le web, sans que la constellation soit ouverte.
        dire("Cherche sur le web les nouvelles du télescope.")
        outil("WebSearch", "télescope première carte")
        time.sleep(2.6)
        capture(c, None, sortie / "1-web-cherche.png")
        e = centre()
        verifier(e["cle"] == "web" and abs(e["x"] - e["l"] / 2) < 6 and e["orbe"] > e["h"] * 0.75, "l'icône du web prend la place de l'orbe, descendue en bas", e)
        rendu("WebSearch", 'Web search results. Links: ' + json.dumps([{"title": a, "url": u} for a, u, _ in PAGES], ensure_ascii=False).replace('", "url"', '","url"'))
        time.sleep(0.8)
        for a, u, d in PAGES:
            core.send({"t": "media", "kind": "monde_etat", "source": "web", "url": u, "apercu": {"titre": a, "site": u.split("/")[2], "texte": "Un extrait de la page, tel qu'elle se décrit.", "image": "", "genre": "page", "date": d}})
        time.sleep(3)
        repondre(RESUME)
        time.sleep(2)
        capture(c, None, sortie / "2-web-resume.png")
        verifier(c.js("document.querySelectorAll('.mn-carte').length") == 5, "les pages contactées ont chacune leur fenêtre")
        infos = c.js("[...document.querySelectorAll('.sv-infos li')].map(e => e.innerText.replace(/\\n+/g, ' | '))") or []
        verifier(len(infos) == 5 and infos[0].startswith("2 nov.") and "18 d" in infos[1] and "20 d" in infos[2], "la timeline range les infos par date de parution", infos)
        verifier("première carte le 18" in (c.js("document.querySelector('.sv-resume')?.innerText") or ""), "le résumé est là")
        verifier(not c.js(couvre), "rien ne se couvre", c.js(couvre))
        verifier(not c.js("!!document.querySelector('[data-paroles]')"), "la réponse n'est pas écrite deux fois")
        core.send({"t": "state", "state": "idle"})
        time.sleep(7)
        verifier(centre()["cle"] == "web" and c.js("document.querySelectorAll('.mn-carte').length") == 5, "Jarvis a fini de parler : tout reste à l'écran", centre())

        # Une autre famille, avec sa propre fiche : même déroulé.
        dire("Et mon agenda ?")
        outil("mcp__communication__agenda", "aujourd'hui")
        time.sleep(2.8)
        verifier(centre()["cle"] == "agenda" and not c.js("document.querySelectorAll('.mn-carte').length"), "l'agenda prend sa place, les pages d'avant sont parties", centre())
        core.send({"t": "media", **AGENDA})
        rendu("mcp__communication__agenda", json.dumps({"rendez_vous": [{"titre": "Atelier du mardi", "debut": "14:00"}, {"titre": "Point avec Claire", "debut": "10:30"}]}))
        repondre("Deux rendez-vous : Claire à dix heures trente, puis l'atelier.")
        time.sleep(4)
        capture(c, None, sortie / "3-agenda.png")
        verifier(centre()["cle"] == "agenda" and len(c.js(BOITES)) == 1, "sa fenêtre sort de l'icône, qui reste au centre", (centre(), c.js(BOITES)))
        infos = c.js("[...document.querySelectorAll('.sv-infos li')].map(e => e.innerText.replace(/\\n+/g, ' | '))") or []
        verifier(infos == ["10:30 | Point avec Claire", "14:00 | Atelier du mardi"], "sa timeline est dans l'ordre des heures", infos)
        verifier(not c.js(couvre), "rien ne se couvre, avec une fiche", c.js(couvre))
        core.send({"t": "state", "state": "idle"})

        # Plusieurs familles à la fois : une au centre, les autres en rang.
        dire("Fais le point.")
        for o in ("mcp__communication__gmail", "mcp__maison__home_overview", "mcp__monde__actus"):
            outil(o)
        time.sleep(3)
        rang = c.js("[...document.querySelectorAll('[data-role=rang]')].map(e => e.dataset.corps)") or []
        verifier(centre()["cle"] == "mails" and set(rang) == {"maison", "actus"}, "plusieurs familles : la première au centre, les autres en rang", (centre(), rang))
        core.send({"t": "media", **MAILS})
        rendu("mcp__communication__gmail", "{}")
        time.sleep(3.2)
        rendu("mcp__maison__home_overview", "{}")
        repondre("Deux mails attendent, la maison est calme.")
        time.sleep(3)
        capture(c, None, sortie / "4-plusieurs.png")
        verifier(not c.js(couvre), "rien ne se couvre, à plusieurs", c.js(couvre))

        # Un réglage ou un geste ne déclenche rien ; Échap ramène l'orbe.
        core.send({"t": "state", "state": "idle"})
        c.appel("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27})
        time.sleep(2.5)
        verifier(centre()["cle"] is None and centre()["orbe"] < centre()["h"] * 0.6, "Échap : l'orbe reprend sa place", centre())
        dire("Baisse le son.")
        outil("mcp__corps__sound", "volume")
        time.sleep(1.5)
        verifier(centre()["cle"] is None, "un réglage ne prend pas la place de l'orbe", centre())
        # Une fiche composée par Jarvis pendant une recherche : les pages lui laissent son côté.
        dire("Cherche, et montre-moi mes rendez-vous.")
        outil("WebSearch", "télescope")
        rendu("WebSearch", json.dumps([{"title": a, "url": u} for a, u, _ in PAGES], ensure_ascii=False))
        core.send({"t": "media", **AGENDA})
        repondre(RESUME)
        time.sleep(5)
        capture(c, None, sortie / "6-web-et-fiche.png")
        verifier(not c.js(couvre) and c.js("document.querySelectorAll('.mn-carte').length") == 4 and len(c.js(BOITES)) == 1, "web et fiche ensemble : chacun son côté", (c.js(couvre), c.js(BOITES)))
        for w, hh in ((1366, 768), (2560, 1440)):
            c.appel("Emulation.setDeviceMetricsOverride", {"width": w, "height": hh, "deviceScaleFactor": 1, "mobile": False})
            dire("Cherche encore.")
            outil("WebSearch", "télescope")
            rendu("WebSearch", json.dumps([{"title": a, "url": u} for a, u, _ in PAGES], ensure_ascii=False))
            repondre(RESUME)
            time.sleep(5)
            capture(c, None, sortie / f"5-{w}.png")
            verifier(not c.js(couvre) and c.js("document.querySelectorAll('.mn-carte').length") == 5, f"en {w}×{hh} : tout tient", c.js(couvre))
        verifier(not c.js("(window.__erreurs || []).length"), "aucune erreur dans la page", c.js("window.__erreurs"))
    finally:
        c.fermer() if hasattr(c, "fermer") else None
    print("tout est vert" if not erreurs else f"{len(erreurs)} échec(s)")
    sys.exit(1 if erreurs else 0)


if __name__ == "__main__":
    main()
